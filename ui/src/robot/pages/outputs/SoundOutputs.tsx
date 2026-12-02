// The speaker and microphone this robot is using. They are chosen in Settings › Voice.
import { useEffect, useState } from 'react';
import { api } from '../../../api';
import type { Device, Settings } from '../../../types';

const named = (devices: Device['audio_devices'], chosen: string | number | null) =>
  chosen === null || chosen === '' ? 'System default' : devices.find(d => d.id === Number(chosen))?.name ?? `Device ${chosen} (not connected)`;

export function SoundOutputs({ onChange }: { onChange: () => void }) {
  const [voice, setVoice] = useState<Settings['voice']>(), [devices, setDevices] = useState<Device['audio_devices']>([]);
  useEffect(() => {
    api<Settings>('/api/settings').then(s => setVoice(s.voice), () => undefined);
    api<Device>('/api/device').then(d => setDevices(d.audio_devices ?? []), () => undefined);
  }, []);
  if (!voice) return null;
  return (
    <div className="output-rows">
      <div><b>Speaker</b><span>{named(devices, voice.output_device)}</span><small>{voice.enabled && voice.speak_replies ? 'Replies are spoken' : 'Replies are not spoken'}</small></div>
      <div><b>Microphone</b><span>{named(devices, voice.input_device)}</span><small>{voice.enabled && voice.microphone_enabled ? 'Listening' : 'Not listening'}</small></div>
      <button className="ghost" onClick={onChange}>Change in Voice settings</button>
    </div>
  );
}
