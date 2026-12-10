import toast from 'react-hot-toast';

// Every result the user must see (saved, failed, warning) goes here, not under a form:
// inline text below a dialog is off-screen on small phones. Toasts sit above every dialog.
// The same message is shown once even if the user taps again (id = text).
export const showSuccess = (message: string) => toast.success(message, { id: `ok:${message}`, duration: 3000 });
export const showError = (message: string) => toast.error(message, { id: `err:${message}`, duration: 5000 });
export const showWarning = (message: string) => toast(message, { id: `warn:${message}`, icon: '⚠️', duration: 5000 });
export const showInfo = (message: string) => toast(message, { id: `info:${message}`, icon: 'ℹ️' });
