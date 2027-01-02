package in.lcodesk.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothClass;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothSocket;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.print.PrintAttributes;
import android.print.PrintDocumentAdapter;
import android.print.PrintManager;
import android.provider.Settings;
import android.util.Base64;
import android.view.Window;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsControllerCompat;

import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.PermissionState;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;

import java.io.IOException;
import java.io.OutputStream;
import java.lang.reflect.Method;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;

/**
 * LCO Desk's own native helpers for the web app (src/lib/native/lcoNative.ts):
 *  - Bluetooth Classic receipt printers (SPP): list the printers paired in phone settings, print ESC/POS bytes.
 *    Chrome cannot reach these printers; this is why operators needed the RawBT app before.
 *  - openBluetoothSettings: the phone's Bluetooth screen, to pair a new printer.
 *  - printHtml / printPage: Android's own print screen (Wi-Fi printers, Save as PDF) for invoices, sticker sheets,
 *    reports and "Normal print" receipts. A browser view inside an app cannot open print windows itself.
 *  - openExternal: open a link in the phone's browser (APK download for updates).
 *  - setSystemBars: colour of the status / gesture bar areas and their icons, to match the app's light / dark theme.
 *    The app is not edge-to-edge (app build drops viewport-fit=cover), so Android keeps it between the bars.
 *
 * The connection stays open for a short while after a print, so the next receipt prints at once.
 * Only paired devices are used: no scanning, so no location or "scan" permission is needed for Bluetooth.
 */
@CapacitorPlugin(
    name = "LcoNative",
    permissions = {
        // Android 12+: "Nearby devices". Older phones get Bluetooth access at install time.
        @Permission(alias = "bluetooth", strings = { Manifest.permission.BLUETOOTH_CONNECT })
    }
)
public class LcoNativePlugin extends Plugin {

    // Standard Serial Port Profile id used by Bluetooth receipt printers.
    private static final UUID SPP = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB");
    private static final int CHUNK = 512;
    private static final long IDLE_CLOSE_SECONDS = 90;

    // One thread: prints never overlap and the socket is only touched here.
    private final ScheduledExecutorService io = Executors.newSingleThreadScheduledExecutor();
    private BluetoothSocket socket;
    private String socketAddress;
    private ScheduledFuture<?> idleClose;
    // Kept until its print job is handed to Android, or the page would be thrown away half loaded.
    private WebView printView;

    // ---------------- permissions ----------------

    private boolean needsBluetoothPermission() {
        return Build.VERSION.SDK_INT >= Build.VERSION_CODES.S
            && getPermissionState("bluetooth") != PermissionState.GRANTED;
    }

    private BluetoothAdapter adapter() {
        BluetoothManager manager = (BluetoothManager) getContext().getSystemService(Context.BLUETOOTH_SERVICE);
        return manager == null ? null : manager.getAdapter();
    }

    /** null = ready; otherwise the call was rejected with a code the web app shows a message for. */
    private BluetoothAdapter readyAdapter(PluginCall call) {
        BluetoothAdapter a = adapter();
        if (a == null) {
            call.reject("This phone has no Bluetooth.", "NO_BLUETOOTH");
            return null;
        }
        if (!a.isEnabled()) {
            call.reject("Bluetooth is off. Turn it on and try again.", "BLUETOOTH_OFF");
            return null;
        }
        return a;
    }

    // ---------------- list paired printers ----------------

    @PluginMethod
    public void listPrinters(PluginCall call) {
        if (needsBluetoothPermission()) {
            requestPermissionForAlias("bluetooth", call, "listPrintersPermission");
            return;
        }
        doListPrinters(call);
    }

    @PermissionCallback
    private void listPrintersPermission(PluginCall call) {
        if (needsBluetoothPermission()) {
            call.reject("Allow \"Nearby devices\" for LCO Desk to use the Bluetooth printer.", "PERMISSION_DENIED");
            return;
        }
        doListPrinters(call);
    }

    @SuppressLint("MissingPermission")
    private void doListPrinters(PluginCall call) {
        BluetoothAdapter a = readyAdapter(call);
        if (a == null) return;
        JSArray list = new JSArray();
        try {
            Set<BluetoothDevice> bonded = a.getBondedDevices();
            if (bonded != null) {
                for (BluetoothDevice d : bonded) {
                    // BLE-only devices cannot take a serial connection; leave them out.
                    if (d.getType() == BluetoothDevice.DEVICE_TYPE_LE) continue;
                    JSObject o = new JSObject();
                    String name = d.getName();
                    o.put("name", name == null || name.isEmpty() ? d.getAddress() : name);
                    o.put("address", d.getAddress());
                    BluetoothClass cls = d.getBluetoothClass();
                    // Printers usually say "imaging"; some cheap ones say nothing (0x1F00 = uncategorized).
                    int major = cls == null ? BluetoothClass.Device.Major.UNCATEGORIZED : cls.getMajorDeviceClass();
                    o.put("likelyPrinter", major == BluetoothClass.Device.Major.IMAGING
                        || major == BluetoothClass.Device.Major.UNCATEGORIZED);
                    list.put(o);
                }
            }
        } catch (SecurityException e) {
            call.reject("Allow \"Nearby devices\" for LCO Desk to use the Bluetooth printer.", "PERMISSION_DENIED");
            return;
        }
        JSObject ret = new JSObject();
        ret.put("printers", list);
        call.resolve(ret);
    }

    // ---------------- print ----------------

    @PluginMethod
    public void print(PluginCall call) {
        if (needsBluetoothPermission()) {
            requestPermissionForAlias("bluetooth", call, "printPermission");
            return;
        }
        doPrint(call);
    }

    @PermissionCallback
    private void printPermission(PluginCall call) {
        if (needsBluetoothPermission()) {
            call.reject("Allow \"Nearby devices\" for LCO Desk to use the Bluetooth printer.", "PERMISSION_DENIED");
            return;
        }
        doPrint(call);
    }

    private void doPrint(PluginCall call) {
        final String address = call.getString("address");
        final String data = call.getString("data");
        if (address == null || address.isEmpty() || data == null) {
            call.reject("Choose a printer first.", "NO_PRINTER");
            return;
        }
        final BluetoothAdapter a = readyAdapter(call);
        if (a == null) return;
        final byte[] bytes;
        try {
            bytes = Base64.decode(data, Base64.DEFAULT);
        } catch (IllegalArgumentException e) {
            call.reject("Receipt data is not valid.", "BAD_DATA");
            return;
        }
        io.execute(() -> {
            try {
                cancelIdleClose();
                try {
                    write(a, address, bytes);
                } catch (IOException first) {
                    // Printer was switched off / went to sleep since the last receipt: connect again once.
                    closeSocket();
                    write(a, address, bytes);
                }
                scheduleIdleClose();
                JSObject ret = new JSObject();
                ret.put("sent", bytes.length);
                call.resolve(ret);
            } catch (SecurityException e) {
                closeSocket();
                call.reject("Allow \"Nearby devices\" for LCO Desk to use the Bluetooth printer.", "PERMISSION_DENIED");
            } catch (IllegalArgumentException e) {
                closeSocket();
                call.reject("Printer not found. Pair it again in phone Bluetooth settings.", "NO_PRINTER");
            } catch (IOException e) {
                closeSocket();
                call.reject("Could not connect to the printer. Check it is on, paired, and not connected to another phone.",
                    "CONNECT_FAILED", e);
            }
        });
    }

    @SuppressLint("MissingPermission")
    private void write(BluetoothAdapter a, String address, byte[] bytes) throws IOException {
        if (socket == null || !socket.isConnected() || !address.equals(socketAddress)) {
            closeSocket();
            socket = connect(a.getRemoteDevice(address));
            socketAddress = address;
        }
        OutputStream out = socket.getOutputStream();
        for (int i = 0; i < bytes.length; i += CHUNK) {
            out.write(bytes, i, Math.min(CHUNK, bytes.length - i));
            out.flush();
            // Small printers have small buffers: give them a moment between chunks.
            try {
                Thread.sleep(8);
            } catch (InterruptedException ie) {
                Thread.currentThread().interrupt();
                throw new IOException("interrupted", ie);
            }
        }
    }

    /** Secure SPP first; then insecure SPP; then channel 1 directly (needed by some cheap printers). */
    @SuppressLint("MissingPermission")
    private BluetoothSocket connect(BluetoothDevice device) throws IOException {
        IOException last;
        try {
            BluetoothSocket s = device.createRfcommSocketToServiceRecord(SPP);
            s.connect();
            return s;
        } catch (IOException e) {
            last = e;
        }
        try {
            BluetoothSocket s = device.createInsecureRfcommSocketToServiceRecord(SPP);
            s.connect();
            return s;
        } catch (IOException e) {
            last = e;
        }
        try {
            Method m = device.getClass().getMethod("createRfcommSocket", int.class);
            BluetoothSocket s = (BluetoothSocket) m.invoke(device, 1);
            if (s != null) {
                s.connect();
                return s;
            }
        } catch (IOException e) {
            last = e;
        } catch (Exception ignored) {
            // Hidden method not available on this phone: report the earlier error.
        }
        throw last;
    }

    private void scheduleIdleClose() {
        idleClose = io.schedule(this::closeSocket, IDLE_CLOSE_SECONDS, TimeUnit.SECONDS);
    }

    private void cancelIdleClose() {
        if (idleClose != null) {
            idleClose.cancel(false);
            idleClose = null;
        }
    }

    private void closeSocket() {
        if (socket != null) {
            try {
                socket.close();
            } catch (IOException ignored) {
                // already closed
            }
        }
        socket = null;
        socketAddress = null;
    }

    @PluginMethod
    public void disconnectPrinter(PluginCall call) {
        io.execute(() -> {
            cancelIdleClose();
            closeSocket();
            call.resolve();
        });
    }

    // ---------------- Android print screen ----------------

    /** Print a whole HTML page we made (invoice, sticker sheet...). JavaScript is off in it: the pages are plain
     *  HTML, and the print screen should never run scripts. Relative links resolve against https://lcodesk.in/. */
    @PluginMethod
    public void printHtml(PluginCall call) {
        final String html = call.getString("html");
        final String job = jobName(call);
        if (html == null || html.isEmpty()) {
            call.reject("Nothing to print.", "NO_CONTENT");
            return;
        }
        getActivity().runOnUiThread(() -> {
            WebView view = new WebView(getActivity());
            view.getSettings().setJavaScriptEnabled(false);
            view.setWebViewClient(new WebViewClient() {
                private boolean done;

                @Override
                public void onPageFinished(WebView v, String url) {
                    if (done) return;
                    done = true;
                    try {
                        startPrint(job, v.createPrintDocumentAdapter(job));
                        call.resolve();
                    } catch (RuntimeException e) {
                        call.reject("Could not open printing on this phone.", "PRINT_FAILED", e);
                    } finally {
                        printView = null;
                    }
                }
            });
            printView = view;
            view.loadDataWithBaseURL("https://lcodesk.in/", html, "text/html", "UTF-8", null);
        });
    }

    /** Print the app screen as it is (pages with a Print button on the page itself). */
    @PluginMethod
    public void printPage(PluginCall call) {
        final String job = jobName(call);
        getActivity().runOnUiThread(() -> {
            try {
                startPrint(job, getBridge().getWebView().createPrintDocumentAdapter(job));
                call.resolve();
            } catch (RuntimeException e) {
                call.reject("Could not open printing on this phone.", "PRINT_FAILED", e);
            }
        });
    }

    private static String jobName(PluginCall call) {
        String n = call.getString("jobName");
        return n == null || n.trim().isEmpty() ? "LCO Desk" : n.trim();
    }

    private void startPrint(String job, PrintDocumentAdapter adapter) {
        PrintManager pm = (PrintManager) getActivity().getSystemService(Context.PRINT_SERVICE);
        if (pm == null) throw new IllegalStateException("no print service");
        pm.print(job, adapter, new PrintAttributes.Builder().build());
    }

    // ---------------- status / gesture bars ----------------

    /** { color: "#rrggbb", darkIcons: true } -> bars show that colour (the window behind the app) with dark or light
     *  icons. Called at start and whenever the app's theme changes. */
    @PluginMethod
    public void setSystemBars(PluginCall call) {
        final String color = call.getString("color", "#ffffff");
        final boolean darkIcons = Boolean.TRUE.equals(call.getBoolean("darkIcons", Boolean.TRUE));
        final int parsed;
        try {
            parsed = Color.parseColor(color);
        } catch (IllegalArgumentException e) {
            call.reject("Not a colour.", "BAD_COLOR");
            return;
        }
        getActivity().runOnUiThread(() -> {
            Window window = getActivity().getWindow();
            window.getDecorView().setBackgroundColor(parsed);
            WindowInsetsControllerCompat bars = WindowCompat.getInsetsController(window, window.getDecorView());
            bars.setAppearanceLightStatusBars(darkIcons);
            bars.setAppearanceLightNavigationBars(darkIcons);
            call.resolve();
        });
    }

    // ---------------- links ----------------

    @PluginMethod
    public void openBluetoothSettings(PluginCall call) {
        try {
            Intent intent = new Intent(Settings.ACTION_BLUETOOTH_SETTINGS);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            getContext().startActivity(intent);
            call.resolve();
        } catch (ActivityNotFoundException e) {
            call.reject("Open Bluetooth in phone settings.", "NO_SETTINGS");
        }
    }

    /** Open a link in the phone's browser / matching app (APK download, Play Store). http(s) only. */
    @PluginMethod
    public void openExternal(PluginCall call) {
        String url = call.getString("url");
        if (url == null || !(url.startsWith("https://") || url.startsWith("http://"))) {
            call.reject("Not a web link.", "BAD_URL");
            return;
        }
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            getContext().startActivity(intent);
            call.resolve();
        } catch (ActivityNotFoundException e) {
            call.reject("No browser on this phone.", "NO_BROWSER");
        }
    }

    @Override
    protected void handleOnDestroy() {
        io.execute(this::closeSocket);
        io.shutdown();
    }
}
