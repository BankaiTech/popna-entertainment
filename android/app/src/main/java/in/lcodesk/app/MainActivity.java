package in.lcodesk.app;

import android.os.Bundle;

import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        // LCO Desk's own plugin (Bluetooth printers, external links). Must be registered before super.onCreate.
        registerPlugin(LcoNativePlugin.class);
        super.onCreate(savedInstanceState);
    }
}
