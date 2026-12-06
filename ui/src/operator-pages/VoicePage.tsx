/** voice page: owns its catalog queries and form state. */
import { useState } from 'react';
import { SettingsPage } from '../SettingsPage';
import { DuplexControls } from '../DuplexControls';
import { api } from '../api';
import type { Settings } from '../types';
import type { Device } from '../types';
import { HINTS, TITLES } from './catalog';
import { Card, Field, Toggle } from './controls';
import { usePageControls, usePageQuery, type PageProps } from './usePageControls';
export function VoicePage(props: PageProps) {
  const { settings, setError } = props;
  const { voice, saveButton } = usePageControls(props);
  const [device, setDevice] = useState<Device | null>(null);
  usePageQuery('/api/device', setDevice, setError, 30000);
  return (
    <SettingsPage title={TITLES.voice} hint={HINTS.voice}>
      <div className="page-actions">{saveButton}</div>
      <DuplexControls advanced voice={settings.voice} disabled={props.state.status==='starting'} onChange={async patch=>{
        const result=await api<{settings:Settings}>('/api/chat/settings',{voice:patch});
        props.setSettings(s=>s?{...s,voice:{...s.voice,duplex:result.settings.voice.duplex,barge_mode:result.settings.voice.barge_mode}}:s);
      }}/>
      <Card title="Speech on this robot">
        <Toggle
          label="Enable the existing speech and hearing pipeline"
          checked={settings.voice.enabled}
          onChange={(b) => voice({ enabled: b })}
        />
        <Toggle
          label="Listen on the selected microphone"
          checked={settings.voice.microphone_enabled}
          onChange={(b) => voice({ microphone_enabled: b })}
        />
        <div className="form-grid">
          {settings.agent.provider==='omni-mlx' && <Field label="Voice pipeline">
            {/* The pipeline is the voice's prefix, so the existing hot swap applies it. */}
            <select aria-label="Voice pipeline" value={settings.voice.voice.includes(':')?settings.voice.voice.split(':')[0]:'kokoro'}
              onChange={(e) => voice({ voice: `${e.target.value}:${settings.voice.voice.split(':').pop() || 'af_heart'}` })}>
              <option value="kokoro">Whisper → Gemma → Kokoro · fastest, tools</option>
              <option value="chatterbox">Whisper → Gemma → Chatterbox · expressive, tools</option>
              <option value="instrument-free">Whisper → Gemma → instrument (free) · experimental</option>
              <option value="instrument-fixed">Whisper → Gemma → instrument (fixed) · experimental</option>
              <option value="haru">Haru-4B speech-to-speech · experimental, no tools</option>
            </select>
          </Field>}
          <Field label="Voice">
            <input
              value={settings.voice.voice}
              list="voice-page-providers"
              onChange={(e) => voice({ voice: e.target.value })}
            />
          </Field>
          <datalist id="voice-page-providers">
            <option value="af_heart" />
            {settings.agent.provider==='omni-mlx' && <>
              <option value="chatterbox:af_heart" />
              <option value="instrument-free:af_heart" />
              <option value="instrument-fixed:af_heart" />
              <option value="haru:af_heart" />
            </>}
          </datalist>
          <Field label="Whisper model">
            <input
              value={settings.voice.hearing}
              onChange={(e) => voice({ hearing: e.target.value })}
            />
          </Field>
          <Field label="Speaker">
            <select
              value={settings.voice.output_device ?? ""}
              onChange={(e) =>
                voice({
                  output_device:
                    e.target.value === "" ? null : Number(e.target.value),
                })
              }
            >
              <option value="">System default</option>
              {device?.audio_devices
                .filter((d) => d.outputs > 0)
                .map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
            </select>
          </Field>
          <Field label="Microphone">
            <select
              value={settings.voice.input_device ?? ""}
              onChange={(e) =>
                voice({
                  input_device:
                    e.target.value === "" ? null : Number(e.target.value),
                })
              }
            >
              <option value="">System default</option>
              {device?.audio_devices
                .filter((d) => d.inputs > 0)
                .map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
            </select>
          </Field>
        </div>
        {settings.voice.voice.startsWith('haru:') && <p className="dim">Haru hears and speaks by itself: it decides when to talk and when to yield, so the interruption controls above do not apply. It cannot use tools, memory or this chat’s context, and nothing transcribes what you say. Typed messages still go to Gemma. Needs about 11 GB more memory.</p>}
        {settings.agent.provider==='omni-mlx' && <p className="dim">Instrument options reconstruct Kokoro speech from oscillator controls. Experimental; no AudioCore network is used.</p>}
        <p className="dim">
          Voice replies play on the robot’s speaker. Audio modules and their
          models must be installed on that device.
        </p>
      </Card>
    </SettingsPage>
  );
}
