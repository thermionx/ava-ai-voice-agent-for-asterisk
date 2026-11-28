import { useEffect, useRef, useState } from 'react';
import axios from 'axios';

declare global {
    interface Window {
        BluetoothPhones?: { mount: (root: HTMLElement, options: { request: (path: string, data?: unknown) => Promise<unknown>; deviceName: string }) => () => void };
    }
}

export default function BluetoothPage() {
    const root = useRef<HTMLDivElement>(null);
    const [error, setError] = useState('');
    useEffect(() => {
        let disposed = false;
        let cleanup: (() => void) | undefined;
        const css = document.createElement('link');
        css.rel = 'stylesheet'; css.href = '/api/bluetooth/panel.css';
        document.head.append(css);
        const script = document.createElement('script');
        script.src = '/api/bluetooth/panel.js';
        script.onload = () => {
            if (disposed || !root.current || !window.BluetoothPhones) return;
            cleanup = window.BluetoothPhones.mount(root.current, {
                deviceName: 'Operator Zero iPhone Gateway',
                request: async (path, data) => {
                    try {
                        const result = data === undefined
                            ? await axios.get('/api/bluetooth/' + path)
                            : await axios.post('/api/bluetooth/' + path, data);
                        return result.data;
                    } catch (e) {
                        if (axios.isAxiosError(e) && (e.response?.status === 401 || e.response?.status === 403)) {
                            cleanup?.();
                            setError('Sign in again to manage Bluetooth phones.');
                        }
                        const detail = axios.isAxiosError(e) ? e.response?.data?.detail : undefined;
                        throw new Error(typeof detail === 'string' ? detail : 'Bluetooth phone service is unavailable. Refresh status before retrying.');
                    }
                },
            });
        };
        script.onerror = () => { if (!disposed) setError('Bluetooth phone service is unavailable on this host.'); };
        document.head.append(script);
        return () => { disposed = true; cleanup?.(); script.remove(); css.remove(); };
    }, []);
    return <div className="p-6 max-w-5xl mx-auto">
        <h1 className="text-2xl font-bold">Bluetooth phones</h1>
        <p className="text-muted-foreground mt-2">Manage the mobile phone used for Bluetooth calls on this Operator Zero host.</p>
        {error && <p role="alert" className="mt-4">{error}</p>}
        <div ref={root} />
    </div>;
}
