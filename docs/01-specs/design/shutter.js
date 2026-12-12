// One browser session stands in for the card. The two example tracks need no files.
export const sounds = ['原厂默认', 'CLICK.RAW', 'SOFT.RAW'];
const tracks = new Map();
const containers = ['RIFF', 'RIFX', 'RF64', 'BW64', 'FORM', 'fLaC', 'OggS', 'caff', '.snd', 'ID3'];

export const isLocal = i => tracks.has(i);

export async function readSound(file, selected) {
  // Use the camera's short-name convention and the FDL filename alphabet.
  if (!/^[a-z0-9_~-]{1,8}\.raw$/i.test(file.name)) throw new Error('请使用 RAW 短文件名');
  const name = file.name.toUpperCase();
  // Same size, frame and container checks as shutter_sound.c::valid_pcm.
  if (file.size < 4 || file.size > 65536 || file.size % 4) throw new Error('RAW 长度无效');
  const bytes = await file.arrayBuffer();
  const tag = String.fromCharCode(...new Uint8Array(bytes, 0, Math.min(8, file.size)));
  if (containers.some(id => tag.startsWith(id)) || tag.slice(4) === 'ftyp') {
    throw new Error('请选择无文件头的 PCM');
  }
  // Keep the selected track intact until the user confirms another sound.
  let i = sounds.indexOf(name);
  if (i < 0) {
    i = sounds.length;
    if (i === 5) i = selected === 3 ? 4 : 3;
  }
  tracks.set(i, new DataView(bytes));
  sounds[i] = name;
  return i;
}

function pcmBuffer(audio, bytes) {
  const buffer = audio.createBuffer(2, bytes.byteLength / 4, 48000);
  for (let channel = 0; channel < 2; channel++) {
    const data = buffer.getChannelData(channel);
    for (let frame = 0; frame < data.length; frame++) {
      data[frame] = bytes.getInt16(frame * 4 + channel * 2, true) / 32768;
    }
  }
  return buffer;
}

function exampleBuffer(audio, i) {
  const hz = [1250, 2500, 570][i];
  const buffer = audio.createBuffer(1, Math.ceil(.22 * audio.sampleRate), audio.sampleRate);
  const data = buffer.getChannelData(0);
  for (let j = 0; j < data.length; ++j) {
    const t = j / audio.sampleRate;
    const dt = t < .08 ? t : t - .08;
    const decay = Math.exp(-dt * (i === 2 ? 65 : 116));
    data[j] = ((Math.random() - .5) + Math.sin(2 * Math.PI * hz * dt) * .42) * decay * .23;
  }
  return buffer;
}

let audio, source;
export async function playSound(i) {
  audio ??= new AudioContext();
  await audio.resume();
  source?.stop();
  source = audio.createBufferSource();
  source.buffer = isLocal(i) ? pcmBuffer(audio, tracks.get(i)) : exampleBuffer(audio, i);
  source.connect(audio.destination);
  source.start();
}
