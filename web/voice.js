'use strict';
(() => {
  let automatic = false,
    sessionId;
  window.stopVoiceAutomation = () => {
    automatic = false;
    window.endInterviewVoice?.();
  };
  window.interviewVoice = (answer, turn) => {
    if (sessionId !== turn.id) {
      automatic = false;
      sessionId = turn.id;
    }
    const panel = el('section', '', 'speech-panel'),
      status = el('span', '准备朗读…'),
      timer = el('strong', '00:00'),
      mic = el('button', '开始回答', 'solid'),
      replay = el('button', '重听问题'),
      stop = el('button', '取消录音'),
      auto = el('input'),
      label = el('label'),
      signal = el('span', '', 'speech-signal');
    mic.type = replay.type = stop.type = 'button';
    auto.type = 'checkbox';
    auto.checked = automatic;
    auto.onchange = () => {
      automatic = auto.checked;
      if (automatic && mode === 'play' && player && !answer.value) record(true);
      if (!automatic && mode === 'play' && arming) reset('已关闭自动开麦');
      if (!automatic && mode === 'countdown') reset('已停止连续对话，请校对后提交。');
    };
    label.append(auto, ' 连续对话 · 提问时开麦，可说话打断，静音 2 秒后校正，3 秒后提交');
    status.setAttribute('role', 'status');
    stop.hidden = true;
    const live = el('div', '', 'live-caption');
    live.hidden = true;
    panel.append(
      box('row', box('row', signal, el('b', '语音面试'), status), timer),
      box('row', box('row', mic, replay, stop), label),
      live,
      el(
        'small',
        '可说「再说一遍」「暂停面试」 · 建议佩戴耳机 · 仅本机处理 · 每次最多 2 分钟 · 不保存录音 · 可校对转写，复盘可导出',
      ),
    );
    let mode = 'idle',
      alive = true,
      ctx,
      player,
      stream,
      processor,
      source,
      transcribed = false,
      serial = 0,
      timeout,
      arming = false,
      interrupt = null,
      ws;
    function captions(id) {
      live.hidden = false;
      live.textContent = '实时字幕 · 正在听…';
      const socket = (ws = new WebSocket('ws://' + location.host + '/v1/career/stream'));
      const pending = [];
      let frame = new Int16Array(3200),
        cursor = 0;
      socket.onopen = () => {
        if (id !== serial) {
          socket.close();
          return;
        }
        socket.send(JSON.stringify(turn));
        for (const chunk of pending) socket.send(chunk);
        pending.length = 0;
      };
      socket.onmessage = (e) => {
        if (id !== serial || mode !== 'record') return;
        live.textContent = JSON.parse(e.data).partial;
        live.dataset.partial = 'yes';
        live.scrollTop = live.scrollHeight;
      };
      socket.onclose = () => {
        if (id === serial && mode === 'record')
          live.textContent = '实时字幕已断开，结束后仍会进行完整转写。';
      };
      return (part) => {
        if (!socket || socket.readyState > 1) return;
        for (const v of part) {
          frame[cursor++] = Math.round(Math.max(-1, Math.min(1, v)) * 32767);
          if (cursor === 3200) {
            if (socket.readyState === 1 && socket.bufferedAmount < 128000) socket.send(frame);
            else if (socket.readyState === 0 && pending.length < 20) pending.push(frame);
            else socket.close();
            frame = new Int16Array(3200);
            cursor = 0;
          }
        }
      };
    }
    function release() {
      clearTimeout(timeout);
      arming = false;
      interrupt = null;
      if (ws) {
        ws.close();
        ws = null;
      }
      live.hidden = true;
      live.textContent = '';
      delete live.dataset.partial;
      if (processor) {
        processor.port.onmessage = null;
        processor.disconnect();
        processor.port.close();
        processor = null;
      }
      source?.disconnect();
      source = null;
      stream?.getTracks().forEach((t) => t.stop());
      stream = null;
      if (player) {
        player.onended = null;
        player.stop();
        player.disconnect();
        player = null;
      }
      if (ctx) ctx.close().catch(() => {});
      ctx = null;
    }
    function change(next, text) {
      mode = next;
      panel.dataset.mode = mode;
      status.textContent = text;
      mic.textContent = mode === 'record' ? '结束并转写' : answer.value ? '重新回答' : '开始回答';
      replay.textContent = mode === 'play' ? '停止朗读' : '重听问题';
      mic.disabled = ['permission', 'decode'].includes(mode);
      replay.disabled = ['record', 'permission', 'decode'].includes(mode);
      stop.hidden = !['record', 'countdown'].includes(mode);
      stop.textContent = mode === 'countdown' ? '停下校对' : '取消录音';
      if (mode === 'countdown') {
        mic.disabled = true;
        replay.disabled = true;
      }
      answer.readOnly = ['permission', 'record', 'decode'].includes(mode);
    }
    function reset(text) {
      ++serial;
      release();
      change('idle', text);
    }
    async function call(op, pcm) {
      const response = await fetch('/v1/career/voice', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...turn, op, pcm }),
      });
      const data = await response.json();
      if (!response.ok)
        throw Error(
          data.error === 'conflict'
            ? '本题已变化，请刷新场次。'
            : data.error === 'busy'
              ? '语音处理中，请稍后重试。'
              : op === 'speak'
                ? '朗读不可用，请检查 Windows 中文语音包。'
                : '本机识别不可用，请检查语音组件。',
        );
      return data;
    }
    async function speak() {
      if (mode === 'play') {
        reset('已停止朗读');
        return;
      }
      if (!alive || mode !== 'idle') return;
      const id = ++serial;
      change('play', '面试官正在准备…');
      try {
        const audio = (ctx = new AudioContext({ sampleRate: 16000 }));
        if (audio.state === 'suspended') {
          await Promise.race([audio.resume(), new Promise((resolve) => setTimeout(resolve, 850))]);
          if (id !== serial) return;
          if (audio.state !== 'running') throw Error('点击「重听问题」启用声音。');
        }
        const { wav } = await call('speak');
        if (id !== serial) return;
        const decoded = await audio.decodeAudioData(
          Uint8Array.from(atob(wav), (c) => c.charCodeAt(0)).buffer,
        );
        if (id !== serial) return;
        player = audio.createBufferSource();
        player.buffer = decoded;
        player.connect(audio.destination);
        player.onended = () => {
          if (id === serial) {
            if (interrupt) {
              interrupt(false);
              return;
            }
            reset('请回答');
            if (
              automatic &&
              !answer.value &&
              document.hasFocus() &&
              !document.querySelector('dialog[open]')
            )
              record();
          }
        };
        change('play', '面试官正在提问');
        player.start();
        if (automatic && !answer.value && document.hasFocus() && !document.querySelector('dialog[open]'))
          record(true);
      } catch (e) {
        if (id === serial) reset(e.message || '请点击重听问题');
      }
    }
    async function finish(chunks, count) {
      if (mode !== 'record') return;
      const id = ++serial;
      release();
      if (count < 4800) {
        change('idle', '录音太短，请再试一次。');
        return;
      }
      change('decode', '正在本机转写…');
      try {
        const pcm = new Int16Array(count);
        let i = 0;
        for (const chunk of chunks)
          for (const value of chunk) pcm[i++] = Math.round(Math.max(-1, Math.min(1, value)) * 32767);
        const bytes = new Uint8Array(pcm.buffer);
        let raw = '';
        for (let k = 0; k < bytes.length; k += 16384)
          raw += String.fromCharCode(...bytes.subarray(k, k + 16384));
        const { text } = await call('listen', btoa(raw));
        if (id !== serial) return;
        if (!text) throw Error('没有识别到语音，请靠近麦克风后重试。');
        if (text.length > answer.maxLength) throw Error('回答过长，请分段概括后重录。');
        const phrase = text.replace(/[，。！？、,.!?\s]/g, '');
        if (automatic && /^(请|麻烦)?(重复问题|再说一遍|再问一遍|重听问题)$/.test(phrase)) {
          change('idle', '重新朗读');
          await speak();
          return;
        }
        if (automatic && phrase === '暂停面试') {
          automatic = auto.checked = false;
          change('idle', '已请求暂停');
          panel.closest('article')?.querySelector('[data-pause-answer]')?.click();
          return;
        }
        answer.value = text;
        answer.dispatchEvent(new Event('input'));
        transcribed = true;
        if (automatic && document.hasFocus() && !document.querySelector('dialog[open]')) {
          let left = 3;
          const tick = () => {
            if (id !== serial) return;
            if (
              !automatic ||
              !document.hasFocus() ||
              document.querySelector('dialog[open]') ||
              answer.value !== text
            ) {
              reset('已暂停，请校对后提交');
              return;
            }
            if (left === 0) {
              reset('已转写');
              panel.closest('article')?.querySelector('[data-submit-answer]')?.click();
              return;
            }
            change('countdown', '已转写 · ' + left-- + ' 秒后提交');
            timeout = setTimeout(tick, 1000);
          };
          tick();
        } else change('idle', '请核对转写，提交后听下一题');
      } catch (e) {
        if (id === serial) change('idle', e.message);
      }
    }
    let done;
    async function record(arm = false) {
      if (arm && (arming || !document.hasFocus() || !player)) return;
      if (mode === 'record') {
        done();
        return;
      }
      if (!alive || !['play', 'idle'].includes(mode)) return;
      if (answer.value.trim() && !confirm('重新录音并成功识别后，将替换当前回答。继续吗？')) return;
      if (!arm) {
        reset('');
        change('permission', '请允许麦克风权限');
      } else arming = true;
      const id = serial;
      try {
        const audio = arm ? ctx : (ctx = new AudioContext({ sampleRate: 16000 }));
        await audio.resume();
        if (id !== serial) return;
        await audio.audioWorklet.addModule('/mic.js');
        if (id !== serial) return;
        const media = await navigator.mediaDevices.getUserMedia({
          audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
        });
        if (id !== serial) {
          media.getTracks().forEach((t) => t.stop());
          return;
        }
        if (arm && (!automatic || !document.hasFocus() || document.querySelector('dialog[open]'))) {
          media.getTracks().forEach((t) => t.stop());
          arming = false;
          return;
        }
        stream = media;
        let count = 0,
          last = -1,
          voiced = 0;
        const chunks = [],
          ring = [];
        let energy = 0,
          feed;
        function begin(spoken) {
          if (id !== serial) return;
          interrupt = null;
          arming = false;
          if (player) {
            player.onended = null;
            player.stop();
            player.disconnect();
            player = null;
          }
          change('record', spoken ? '已打断提问 · 正在听' : '正在听 · 麦克风已开启');
          feed = captions(id);
          if (spoken) {
            for (const part of ring) {
              chunks.push(part);
              count += part.length;
              feed(part);
            }
            voiced = 16;
            last = count;
          }
          timeout = setTimeout(done, 120000);
        }
        done = () => finish(chunks, count);
        processor = new AudioWorkletNode(audio, 'interview-recorder');
        source = audio.createMediaStreamSource(stream);
        processor.port.onmessage = ({ data }) => {
          if (id !== serial) return;
          if (arming && mode === 'play') {
            if (!document.hasFocus() || document.querySelector('dialog[open]')) {
              reset('麦克风已关闭');
              return;
            }
            ring.push(data);
            if (ring.length > 72) ring.shift();
            let sum = 0;
            for (const x of data) sum += x * x;
            energy = Math.max(0, energy + (sum / data.length > 0.00075 ? 2 : -1));
            if (energy >= 28) begin(true);
            return;
          }
          if (mode !== 'record') return;
          const part = data.subarray(0, Math.min(data.length, 1920000 - count));
          chunks.push(part);
          feed(part);
          count += part.length;
          const sec = Math.floor(count / 16000);
          const stamp =
            String(Math.floor(sec / 60)).padStart(2, '0') + ':' + String(sec % 60).padStart(2, '0');
          if (timer.textContent !== stamp) timer.textContent = stamp;
          if (part.some((v) => Math.abs(v) > 0.028)) {
            last = count;
            voiced++;
          }
          if (count >= 1920000 || (automatic && voiced > 12 && count - last > 32000)) done();
        };
        if (arm) {
          interrupt = begin;
          change('play', '麦克风已开启 · 可直接打断提问');
        } else begin(false);
        timer.textContent = '00:00';
        source.connect(processor);
        processor.connect(audio.destination);
      } catch (e) {
        if (id === serial)
          reset(
            e.name === 'NotAllowedError'
              ? '麦克风被拒绝，请在浏览器地址栏授权。'
              : '无法录音，请检查麦克风或使用新版 Edge。',
          );
      }
    }
    mic.onclick = () => (interrupt ? interrupt(true) : record());
    replay.onclick = speak;
    stop.onclick = () => {
      if (mode === 'countdown') {
        auto.checked = automatic = false;
        reset('请校对后提交。');
      } else reset('已取消，保留原回答');
    };
    answer.addEventListener('input', () => {
      if (mode === 'countdown') reset('已暂停，请校对后提交。');
    });
    function hidden() {
      if (document.hidden) {
        auto.checked = automatic = false;
        if (mode !== 'decode') reset('已停止播放或录音');
      }
    }
    document.addEventListener('visibilitychange', hidden);
    function close() {
      alive = false;
      reset('');
      document.removeEventListener('visibilitychange', hidden);
      window.removeEventListener('pagehide', close);
    }
    window.addEventListener('pagehide', close);
    window.pauseInterviewVoice = () => {
      auto.checked = automatic = false;
      if (alive && mode !== 'decode') reset('语音已暂停');
    };
    window.endInterviewVoice = close;
    return {
      panel,
      start: speak,
      spoken: () => transcribed,
      busy: () => ['permission', 'record', 'decode'].includes(mode),
    };
  };
})();
