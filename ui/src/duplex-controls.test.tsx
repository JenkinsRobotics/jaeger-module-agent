import React from 'react';
import {cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import {DuplexControls} from './DuplexControls';
import type {Settings} from './types';
afterEach(()=>{cleanup();vi.unstubAllGlobals();});
const voice={enabled:true,microphone_enabled:true,barge_mode:'stop'} as Settings['voice'];
test('comparison controls retain capture and toggle policy independently',async()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>({supported:true,microphone_active:true,packets:20,capture_drops:0})})));
  const save=vi.fn(async()=>{});
  render(<DuplexControls voice={voice} onChange={save}/>);
  await screen.findByLabelText('Interruption method');
  fireEvent.change(screen.getByLabelText('Interruption method'),{target:{value:'words'}});
  await waitFor(()=>expect(save).toHaveBeenCalledWith(expect.objectContaining({duplex:expect.objectContaining({method:'words',aec:true})})));
  await waitFor(()=>expect((screen.getByLabelText('Allow automatic interruption') as HTMLInputElement).disabled).toBe(false));
  fireEvent.click(screen.getByLabelText('Allow automatic interruption'));
  await waitFor(()=>expect(save).toHaveBeenLastCalledWith({barge_mode:'continue'}));
  expect(screen.getByRole('status').textContent).toContain('Mic active');
  for(const [patch] of save.mock.calls as unknown as [Record<string,unknown>][])expect(patch).not.toHaveProperty('microphone_enabled');
});
test('unsupported engines do not display nonfunctional switches',async()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>({supported:false})})));
  const {container}=render(<DuplexControls voice={voice} onChange={async()=>{}}/>);
  await waitFor(()=>expect(fetch).toHaveBeenCalled());
  expect(container.querySelector('fieldset')).toBeNull();
});
test('settings page exposes every timing knob and saves a valid edit',async()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>({supported:true})})));
  const save=vi.fn(async()=>{});
  render(<DuplexControls advanced voice={voice} onChange={save}/>);
  const field=await screen.findByLabelText('Silence that ends your turn') as HTMLInputElement;
  expect(screen.getAllByRole('spinbutton')).toHaveLength(13);
  fireEvent.focusOut(field,{target:{value:'5'}});           // out of range: put back, not saved
  expect(field.value).toBe('650');expect(save).not.toHaveBeenCalled();
  fireEvent.focusOut(field,{target:{value:'500'}});
  await waitFor(()=>expect(save).toHaveBeenCalledWith({duplex:expect.objectContaining({end_silence_ms:500,method:'dynamic'})}));
});
