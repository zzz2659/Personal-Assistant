'use strict';
(() => {
  const dialog = $('interviewCall');
  const icons = {
    phone: 'M6 3H3Q2 3 2 5Q4 20 19 22Q21 22 21 20V17L16 14L13 16Q9 14 8 11L10 8L7 3Z',
    video: 'M3 6H14Q16 6 16 8V16Q16 18 14 18H4Q2 18 2 16V8Q2 6 3 6ZM16 10L22 6V18L16 14Z',
    mic: 'M9 6a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0ZM5 11a7 7 0 0 0 14 0M12 18v4M9 22h6',
    hang: 'M2 15Q0 13 3 10Q12 4 21 10Q24 13 22 15L18 16Q16 17 16 12Q12 10 8 12Q8 17 6 16Z',
    cc: 'M4 5H20Q22 5 22 7V17Q22 19 20 19H4Q2 19 2 17V7Q2 5 4 5ZM10 10a3 3 0 1 0 0 4M18 10a3 3 0 1 0 0 4',
    next: 'M9 5L16 12L9 19',
  };
  function icon(key, off = false) {
    const ns = 'http://www.w3.org/2000/svg',
      svg = document.createElementNS(ns, 'svg'),
      p = document.createElementNS(ns, 'path');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    p.setAttribute('d', icons[key] + (off ? ' M3 3L21 21' : ''));
    svg.append(p);
    return svg;
  }
  const labels = { phone: '电话面试', video: '视频面试' };
  window.interviewModes = (s, local) => {
    const options = box('call-modes');
    for (const mode of ['phone', 'video']) {
      const b = el('button', '', 'call-option');
      b.append(
        box('call-icon', icon(mode)),
        box(
          '',
          el('b', labels[mode]),
          el(
            'small',
            mode === 'phone' ? '实时语音 · 随时打断，自然追问' : '虚拟面试官 · 可选本机画面',
          ),
        ),
        icon('next'),
      );
      b.onclick = () => setup(s, mode);
      options.append(b);
    }
    options.append(
      box('call-local', el('small', '本地练习 · 3 道主问题 + 1 次追问，可逐题校对转写'), local),
    );
    return options;
  };

  const messages = {
    realtime_key: '请检查 OpenAI API 密钥和实时模型访问权限。',
    realtime_limit: '实时语音额度不足或请求过于频繁，请检查用量限制。',
    realtime_connect: '实时语音连接失败，请检查网络和模型权限。本次未切换模型。',
    provider_key: '请填写有效的 OpenAI API 密钥。',
    vault: '无法读写本机加密配置，请检查 Windows 用户。',
    forbidden: '确认已过期，请重新打开面试并核对资料。',
    conflict: '场次已变化，请从最近练习重新打开。',
    unsupported: '此服务未启用实时语音。',
  };
  async function request(body, signal) {
    const response = await fetch('/v1/career/realtime', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    });
    const data = await response.json();
    if (!response.ok) throw Error(messages[data.error] || '操作未完成，请检查本地服务。');
    return data;
  }
  const pad = (n) => String(n).padStart(2, '0');
  let active = null;
  async function setup(s, mode) {
    if (dialog.open) return;
    const params = { id: s.id, rev: s.rev, mode };
    const controller = new AbortController();
    $('callTitle').textContent = labels[mode];
    $('callInfo').textContent = [s.job.name, s.data.round, s.data.minutes + ' 分钟'].join(' · ');
    $('callKey').value = $('callMaterial').textContent = $('callError').textContent = '';
    $('callKeyPanel').hidden = true;
    $('callDisclosure').open = false;
    $('callProvider').textContent = '正在读取实时语音配置…';
    $('cameraNote').hidden = mode !== 'video';
    $('callSetup').hidden = false;
    $('callRoom').hidden = true;
    $('callStart').disabled = true;
    $('callClose').onclick = () => dialog.close();
    dialog.onclose = () => {
      controller.abort();
      $('callKey').value = $('callMaterial').textContent = '';
    };
    dialog.showModal();
    async function preview() {
      $('callStart').disabled = true;
      try {
        const data = await request({ ...params, op: 'preview' }, controller.signal);
        if (controller.signal.aborted) return;
        $('callProvider').textContent = 'OpenAI · ' + data.model + ' · 原生实时语音';
        $('callKeyPanel').hidden = false;
        $('callKeyPanel').open = !data.configured;
        $('callKeyState').textContent = data.configured
          ? '已配置 API 密钥 · 管理'
          : '需要配置 OpenAI API 密钥';
        $('removeCallKey').hidden = !data.saved;
        $('callMaterial').textContent = data.instructions;
        $('callStart').disabled = !data.configured;
        $('callStart').onclick = () => {
          if (active) return;
          $('callKey').value = '';
          $('callSetup').hidden = true;
          $('callRoom').hidden = false;
          dialog.scrollTop = 0;
          active = new Call(s, params, data.ticket);
          active.start();
        };
      } catch (e) {
        if (!controller.signal.aborted) $('callError').textContent = e.message;
      }
    }
    async function configure(key) {
      $('callError').textContent = '';
      $('saveCallKey').disabled = $('removeCallKey').disabled = $('callStart').disabled = true;
      try {
        await request({ op: 'configure', key, confirmed: true }, controller.signal);
        $('callKey').value = '';
        await preview();
      } catch (e) {
        $('callError').textContent = e.message;
      } finally {
        $('saveCallKey').disabled = $('removeCallKey').disabled = false;
      }
    }
    $('saveCallKey').onclick = () => {
      const k = $('callKey').value.trim();
      if (!k) {
        $('callError').textContent = messages.provider_key;
        return;
      }
      configure(k);
    };
    $('removeCallKey').onclick = () => configure('');
    await preview();
  }

  // Reserve the chronological position at speech start. Input transcription can
  // finish after the next interviewer response has already started.
  class Transcript {
    constructor() {
      this.rows = new Map();
      $('callCaptions').replaceChildren();
    }
    accept(event) {
      const type = event.type,
        id = event.item_id;
      const user =
        type.startsWith('conversation.item.input_audio_transcription.') ||
        type === 'input_audio_buffer.speech_started' ||
        type === 'input_audio_buffer.committed';
      if (!id || (!user && !type.startsWith('response.output_audio_transcript.'))) return;
      if (!this.rows.has(id)) {
        const role = user ? 'user' : 'assistant',
          line = el('span');
        const node = box('', el('b', user ? '我' : '面试官'), line);
        $('callCaptions').append(node);
        this.rows.set(id, { role, line, node, text: '' });
      }
      const row = this.rows.get(id);
      if (type.endsWith('.failed')) row.failed = true;
      if (typeof event.transcript === 'string') {
        row.text = event.transcript;
        row.done = true;
      } else if (!row.done && typeof event.delta === 'string') row.text += event.delta;
      row.line.textContent = row.text || (row.failed ? '转写失败' : '…');
      const captions = $('callCaptions');
      captions.scrollTop = captions.scrollHeight;
    }
    lines() {
      return [...this.rows.values()]
        .filter((r) => r.text.trim())
        .map(({ role, text }) => ({ role, text }));
    }
  }

  function control(id, key, label, pressed, off = false) {
    const b = $(id);
    b.replaceChildren(box('call-icon', icon(key, off)), el('span', label));
    if (pressed !== undefined) b.setAttribute('aria-pressed', String(pressed));
  }
  const stop = (stream) => stream?.getTracks().forEach((t) => t.stop());
  class Call {
    constructor(session, params, ticket) {
      this.s = session;
      this.params = params;
      this.ticket = ticket;
      this.video = params.mode === 'video';
      this.history = new Transcript();
      this.abort = new AbortController();
      this.seconds = 0;
      this.ended = false;
      this.audio = new Audio();
      this.audio.autoplay = true;
      $('callMode').textContent = labels[params.mode] + ' · ' + session.data.round;
      $('callJob').textContent = session.job.name;
      $('callTime').textContent = '00:00';
      $('callWarning').textContent = '';
      $('callControls').hidden = $('callCaptions').hidden = false;
      $('callRecovery').hidden = $('selfView').hidden = $('playRemote').hidden = true;
      $('phoneHero').hidden = this.video;
      $('interviewer').toggleAttribute('hidden', !this.video);
      $('camToggle').hidden = !this.video;
      $('camToggle').disabled = $('micToggle').disabled = true;
      control('micToggle', 'mic', '静音', false);
      control('hangUp', 'hang', '挂断');
      control('captionToggle', 'cc', '字幕', true);
      control('camToggle', 'video', '开摄像头', false, true);
      $('micToggle').onclick = () => {
        const t = this.mic.getAudioTracks()[0];
        t.enabled = !t.enabled;
        control('micToggle', 'mic', t.enabled ? '静音' : '取消静音', !t.enabled, !t.enabled);
        this.status();
      };
      $('captionToggle').onclick = () => {
        const cap = $('callCaptions');
        cap.hidden = !cap.hidden;
        cap.scrollTop = cap.scrollHeight;
        $('captionToggle').setAttribute('aria-pressed', String(!cap.hidden));
      };
      $('camToggle').onclick = () => this.camera();
      $('hangUp').onclick = () => this.end();
      $('playRemote').onclick = () => this.play();
      this.status('正在连接…');
    }
    status(text) {
      $('callStatus').textContent =
        text ||
        (this.talking
          ? '面试官正在说话'
          : !this.mic?.getAudioTracks()[0]?.enabled
            ? '麦克风已静音'
            : this.thinking
              ? '面试官在思考'
              : '正在聆听');
    }
    async play() {
      try {
        await this.audio.play();
        $('playRemote').hidden = true;
      } catch {
        if (!this.ended) $('playRemote').hidden = false;
      }
    }
    async camera() {
      if (this.cam) {
        this.closeCamera();
        return;
      }
      $('camToggle').disabled = true;
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: 'user' },
          audio: false,
        });
        if (this.ended) {
          stop(stream);
          return;
        }
        this.cam = stream;
        stream.getVideoTracks()[0].onended = () => this.closeCamera();
        $('selfCamera').srcObject = stream;
        $('selfView').hidden = false;
        control('camToggle', 'video', '关摄像头', true);
      } catch {
        if (!this.ended) $('callWarning').textContent = '摄像头不可用，语音通话可继续。';
      } finally {
        if (!this.ended) $('camToggle').disabled = false;
      }
    }
    closeCamera() {
      stop(this.cam);
      this.cam = null;
      $('selfCamera').srcObject = null;
      $('selfView').hidden = true;
      control('camToggle', 'video', '开摄像头', false, true);
    }
    measure(stream) {
      const analyser = this.ctx.createAnalyser();
      analyser.fftSize = 512;
      this.ctx.createMediaStreamSource(stream).connect(analyser);
      return analyser;
    }
    draw() {
      const canvas = $('callWave'),
        c = canvas.getContext('2d'),
        samples = new Uint8Array(512);
      let level = 0;
      const update = () => {
        const meter = this.talking ? this.output : this.input;
        let volume = 0;
        if (meter) {
          meter.getByteTimeDomainData(samples);
          for (const v of samples) volume += (v - 128) ** 2;
        }
        level = 0.6 * level + 0.4 * Math.min(1, Math.sqrt(volume / 512) / 14);
        $('callMouth').setAttribute('ry', 1.6 + (this.talking ? level * 10 : 0));
        c.clearRect(0, 0, 360, 68);
        c.fillStyle = '#a2e8ce';
        for (let i = 0; i < 35; i++) {
          const h = 5 + level * (28 + 25 * Math.sin(i * 1.4 + performance.now() / 160));
          c.beginPath();
          c.roundRect(5 + i * 10, 34 - h / 2, 5, h, 3);
          c.fill();
        }
        this.frame = requestAnimationFrame(update);
      };
      update();
    }
    async start() {
      this.timeout = setTimeout(() => this.end('连接超时，请检查网络后重新接通。'), 35000);
      try {
        this.ctx = new AudioContext();
        this.ctx.resume().catch(() => {});
        this.draw();
        const stream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
          video: false,
        });
        if (this.ended) {
          stop(stream);
          return;
        }
        this.mic = stream;
        this.input = this.measure(stream);
        const pc = (this.pc = new RTCPeerConnection());
        const track = stream.getAudioTracks()[0];
        track.onended = () => this.end('麦克风已断开。');
        pc.addTrack(track, stream);
        $('micToggle').disabled = false;
        pc.ontrack = ({ track }) => {
          if (this.ended || track.kind !== 'audio') return;
          const remote = new MediaStream([track]);
          this.audio.srcObject = remote;
          this.output = this.measure(remote);
          this.play();
        };
        pc.onconnectionstatechange = () => {
          if (['failed', 'disconnected', 'closed'].includes(pc.connectionState))
            this.end('通话连接已中断。');
        };
        const dc = (this.channel = pc.createDataChannel('oai-events'));
        dc.onmessage = ({ data }) => {
          if (this.ended) return;
          try {
            this.receive(JSON.parse(data));
          } catch {
            this.end('通话数据异常。');
          }
        };
        dc.onclose = dc.onerror = () => this.end('通话连接已中断。');
        dc.onopen = () => {
          if (this.ended) return;
          clearTimeout(this.timeout);
          this.begin = performance.now();
          this.status('已接通');
          $('camToggle').disabled = false;
          dc.send(JSON.stringify({ type: 'response.create' }));
          this.timer = setInterval(() => this.tick(), 500);
        };
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);
        if (this.ended) return;
        const result = await request(
          { ...this.params, op: 'connect', consent: true, ticket: this.ticket, sdp: offer.sdp },
          this.abort.signal,
        );
        if (!this.ended) await pc.setRemoteDescription({ type: 'answer', sdp: result.sdp });
      } catch (e) {
        if (!this.ended)
          this.end(
            !this.mic
              ? '无法开启麦克风，请检查设备和浏览器权限。'
              : Object.values(messages).includes(e.message)
                ? e.message
                : '无法建立实时通话，请检查网络或本地服务。',
          );
      }
    }
    tick() {
      if (this.ended) return;
      this.seconds = Math.floor((performance.now() - this.begin) / 1000);
      $('callTime').textContent = pad(Math.floor(this.seconds / 60)) + ':' + pad(this.seconds % 60);
      const left = this.s.data.minutes * 60 - this.seconds;
      if (left <= 0) {
        this.end('已到本场目标时间。');
        return;
      }
      if (left <= 120 && !this.wrap && this.channel.readyState === 'open') {
        this.wrap = true;
        this.channel.send(
          JSON.stringify({
            type: 'conversation.item.create',
            item: {
              type: 'message',
              role: 'system',
              content: [
                {
                  type: 'input_text',
                  text: '只剩两分钟。听完本次回答后邀请候选人反问，再简短道别。',
                },
              ],
            },
          }),
        );
      }
    }
    receive(e) {
      this.history.accept(e);
      switch (e.type) {
        case 'error':
          return this.end('实时模型未能继续，请检查账户权限及额度。');
        case 'response.done':
          if (e.response?.status === 'failed')
            return this.end('语音生成失败，请检查账户权限及额度。');
          break;
        case 'conversation.item.input_audio_transcription.failed':
          $('callWarning').textContent = '部分语音未能转写，复盘可能不完整。';
          break;
        case 'input_audio_buffer.speech_started':
          this.talking = this.thinking = false;
          break;
        case 'input_audio_buffer.speech_stopped':
          this.thinking = true;
          break;
        case 'output_audio_buffer.started':
          this.thinking = false;
          this.talking = true;
          break;
        case 'output_audio_buffer.stopped':
        case 'output_audio_buffer.cleared':
          this.talking = this.thinking = false;
          break;
      }
      this.status();
    }
    release() {
      this.ended = true;
      clearTimeout(this.timeout);
      clearInterval(this.timer);
      cancelAnimationFrame(this.frame);
      this.abort.abort();
      stop(this.mic);
      this.closeCamera();
      this.channel?.close();
      this.pc?.close();
      this.audio.pause();
      this.audio.srcObject = null;
      this.ctx?.close().catch(() => {});
      $('callMouth').setAttribute('ry', 1.6);
    }
    async end(note = '') {
      if (this.ended) return;
      this.release();
      $('callControls').hidden = true;
      this.status('已挂断');
      const lines = this.history.lines();
      if (!lines.some((l) => l.role === 'user')) {
        active = null;
        dialog.close();
        tell(note || '已挂断。没有收到回答转写，可以重新开始。');
        return;
      }
      const incomplete = [...this.history.rows.values()].some((r) => !r.done);
      const save = async () => {
        $('callRecovery').hidden = true;
        this.status('正在保存复盘…');
        try {
          const { session } = await request({
            ...this.params,
            op: 'finish',
            lines,
            seconds: this.seconds,
          });
          active = null;
          dialog.close();
          await show(session);
          tell(
            [note, incomplete ? '部分字幕未完成，已保留收到的内容。' : '']
              .filter(Boolean)
              .join(' '),
            !incomplete,
          );
        } catch (e) {
          if (!dialog.open) {
            tell(e.message);
            return;
          }
          this.status('已挂断');
          $('callWarning').textContent = '本机保存失败。可重新保存或复制字幕后放弃记录。';
          $('callCaptions').hidden = $('callRecovery').hidden = false;
        }
      };
      $('retryCall').onclick = save;
      $('discardCall').onclick = () => {
        active = null;
        dialog.close();
      };
      await save();
    }
  }
  dialog.oncancel = (e) => {
    if (!active) return;
    e.preventDefault();
    active.end();
  };
  window.addEventListener('beforeunload', (e) => {
    if (active) {
      e.preventDefault();
      e.returnValue = '';
    }
  });
  window.addEventListener('pagehide', () => {
    if (active && !active.ended) active.release();
    active = null;
    if (dialog.open) dialog.close();
  });
})();
