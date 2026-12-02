// Ubuntu check: does the fast Hebrew model run in transformers.js, and how well?
import { pipeline } from '@huggingface/transformers';
import wavefile from 'wavefile';
import fs from 'node:fs';
const wav = new wavefile.WaveFile(fs.readFileSync(process.argv[2]));
wav.toBitDepth('32f'); wav.toSampleRate(16000);
let s = wav.getSamples(); if (Array.isArray(s)) s = s[0];
const pipe = await pipeline('automatic-speech-recognition', 'itayinbar/Ozen-v1', { dtype: 'fp32', device: 'cpu' });
for (let i = 0; i < 2; i++) {
  const t = Date.now();
  const out = await pipe(new Float32Array(s));
  console.log('text:', out.text, '| seconds:', (Date.now() - t) / 1000);
}
