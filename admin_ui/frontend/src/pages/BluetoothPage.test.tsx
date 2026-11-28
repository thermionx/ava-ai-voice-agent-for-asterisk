// @vitest-environment jsdom
import { render, screen, waitFor, cleanup } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import axios from 'axios';
import BluetoothPage from './BluetoothPage';
vi.mock('axios', () => ({ default: { get: vi.fn(), post: vi.fn(), isAxiosError: (e: any) => Boolean(e.response) } }));
afterEach(() => { cleanup(); delete window.BluetoothPhones; });
beforeEach(() => { vi.clearAllMocks(); });
function loaded() { document.querySelector<HTMLScriptElement>('script[src="/api/bluetooth/panel.js"]')!.dispatchEvent(new Event('load')); }
describe('shared Bluetooth page', () => {
 it('uses the authenticated transport and disposes the panel on navigation', async () => {
  const dispose=vi.fn();const mount=vi.fn(()=>dispose);window.BluetoothPhones={mount};
  const view=render(<BluetoothPage />);loaded();
  expect(mount).toHaveBeenCalledOnce();
  vi.mocked(axios.get).mockResolvedValue({data:{configured:false}});
  const options=(mount.mock.calls[0] as any)[1];
  await options.request('status');expect(axios.get).toHaveBeenCalledWith('/api/bluetooth/status');
  vi.mocked(axios.post).mockResolvedValue({data:{ok:true}});
  await options.request('action/pin',{pin:'001234',enabled:true});
  expect(axios.post).toHaveBeenCalledWith('/api/bluetooth/action/pin',{pin:'001234',enabled:true});
  view.unmount();expect(dispose).toHaveBeenCalledOnce();
 });
 it('clears the panel when authentication expires', async () => {
  const dispose=vi.fn();const mount=vi.fn(()=>dispose);window.BluetoothPhones={mount};render(<BluetoothPage />);loaded();
  vi.mocked(axios.get).mockRejectedValue({response:{status:401}});
  await expect((mount.mock.calls[0] as any)[1].request('status')).rejects.toThrow();
  await waitFor(()=>expect(screen.getByRole('alert').textContent).toContain('Sign in again'));
  expect(dispose).toHaveBeenCalled();
 });
 it('reports an absent service without mounting hardware controls', async () => {
  render(<BluetoothPage />);
  document.querySelector<HTMLScriptElement>('script[src="/api/bluetooth/panel.js"]')!.dispatchEvent(new Event('error'));
  expect((await screen.findByRole('alert')).textContent).toContain('unavailable');
 });
});
