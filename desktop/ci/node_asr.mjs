// Ubuntu check: the fast Hebrew model in transformers.js, with the same plain generation the app uses.
import { env, AutoProcessor, AutoTokenizer, AutoModelForSpeechSeq2Seq, PreTrainedModel } from '@huggingface/transformers';
import wavefile from 'wavefile';
import fs from 'node:fs';
const repo = 'itayinbar/Ozen-v1';
const [proc, tok, model] = await Promise.all([AutoProcessor.from_pretrained(repo), AutoTokenizer.from_pretrained(repo),
  AutoModelForSpeechSeq2Seq.from_pretrained(repo, { dtype: 'fp32', device: 'cpu' })]);
for (const f of process.argv.slice(2)) {
  const wav = new wavefile.WaveFile(fs.readFileSync(f));
  wav.toBitDepth('32f'); wav.toSampleRate(16000);
  let s = wav.getSamples(); if (Array.isArray(s)) s = s[0];
  const t = Date.now();
  const inputs = await proc(new Float32Array(s));
  const ids = await PreTrainedModel.prototype.generate.call(model, { ...inputs, max_new_tokens: 220 });
  console.log(`${f} text:`, tok.batch_decode(ids, { skip_special_tokens: true })[0], '| seconds:', (Date.now() - t) / 1000);
}
