'use strict';
async function applicationPanel({
  snippets,
  body,
  dialog,
  notice,
  action,
  link,
  input,
  field,
  select,
  pair,
  buttons,
  heading,
  list,
}) {
  const call = (op, args = {}) => list('apply', { op, ...args });
  let data = await call('list');
  function show(next = data) {
    data = next;
    dialog.scrollTop = 0;
    body.replaceChildren();
    const profile = data.profile;
    if (data.active) {
      const current = data.rows.find((r) => r.url === data.active);
      const close = action('结束本次操作', async () => {
        if (
          await confirmView(
            '关闭投递窗口？',
            '未保存的官网表单可能丢失。已上传的资料或已发出的申请不会撤销。',
            el('p', current.title),
            '关闭窗口',
          )
        ) {
          show(await call('close'));
          notice('已关闭投递窗口。', true);
        }
      });
      const guide = heading(
        current.company + ' · ' + current.title,
        '请在独立 Edge 内完成登录并进入对应岗位的申请表。若官网按钮表示直接提交，请勿提前点击。助手不会代选声明、同意条款或回答未知问题。',
      );
      const summary = box('apply-preview');
      const review = action(
        '检查官网表单',
        async () => {
          summary.replaceChildren();
          const key = { url: current.url, revision: profile.revision };
          const snap = await call('preview', key);
          const filling = snap.mode === 'fill';
          const lines = [
            current.company + ' · ' + current.title,
            current.info,
            '目标网站 ' + new URL(current.url).hostname,
            '账号 ' + snap.alias,
            '本机简历 ' + profile.filename,
          ];
          if (snap.plan.length)
            lines.push('', '准备填写', ...snap.plan.map((f) => f.label + '  ' + f.value));
          if (Object.keys(snap.filled).length)
            lines.push(
              '',
              '官网已有值 · 保留原值',
              ...Object.entries(snap.filled).map(([k, v]) => k + '  ' + v),
            );
          if (snap.pending.length) lines.push('', '官网当前必填空项', ...snap.pending);
          const text = lines.join('\n');
          summary.append(el('pre', text));
          if (snap.mode === 'manual') {
            summary.append(
              el(
                'p',
                '没有可自动填写的空项，或未识别到唯一的最终提交按钮。请在官网核对并补全，再重新检查。',
              ),
            );
            return;
          }
          const label = filling ? '确认写入官网' : '确认投递此岗位';
          const yes = await confirmView(
            label,
            filling
              ? '这些信息会发送给招聘网站，可能立即保存。若下方包含附件，将上传完整 PDF。本次不点击提交。'
              : '请对照独立 Edge 窗口逐项检查全部内容、附件、账号和声明。确认后将点击官网「' +
                  snap.button +
                  '」，可能无法撤销。',
            el('pre', text),
            label,
          );
          if (!yes) {
            notice('已取消本次操作。', true);
            return;
          }
          const result = await call(snap.mode, { ...key, ticket: snap.ticket, confirmed: true });
          if (filling) {
            notice(result.state + '，补齐其他必填项后再点「检查官网表单」。', true);
          } else {
            show(await call('list'));
            notice(
              result.state === '已投递'
                ? '官网已显示投递成功。'
                : '已锁定此次尝试，请在官网核实结果。不会自动重试。',
              result.state === '已投递',
            );
          }
        },
        'solid',
      );
      body.append(guide, el('p', current.info), buttons(close), snippets(), summary);
      if (!current.state) body.children[2].append(review);
      else summary.append(el('b', current.state + ' · 请在官网查看投递记录。'));
      return;
    }
    const file = el('input');
    file.type = 'file';
    file.accept = '.pdf';
    file.setAttribute('aria-label', '投递用 PDF');
    file.onchange = async () => {
      const f = file.files[0];
      if (!f) return;
      try {
        if (f.size > 5 * 1024 * 1024) throw Error(errors.large);
        if (
          !(await confirmView(
            '导入投递简历',
            '完整 PDF 与解析字段将加密保存在本机，替换原投递简历。不会发给模型或招聘网站。',
            el('p', f.name),
            '本机导入',
          ))
        )
          return;
        const encoded = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(reader.result.split(',')[1]);
          reader.onerror = () => reject(Error(errors.document));
          reader.readAsDataURL(f);
        });
        await api('resume', { filename: f.name, data: encoded, confirmed: true });
        data = await call('list');
        edit();
      } catch (e) {
        notice(e.message);
      } finally {
        file.value = '';
      }
    };
    const banner = box(
      'apply-profile',
      heading(
        profile.filename || '导入投递用 PDF',
        profile.fields
          ? [
              profile.fields['学历'],
              profile.fields['毕业时间'] + ' 毕业',
              profile.fields['到岗时间'] || '到岗待确认',
              '每周 ' + (profile.fields['每周出勤天数'] || '—') + ' 天',
              (profile.fields['实习月数'] || '—') + ' 个月',
            ]
              .filter(Boolean)
              .join(' · ')
          : '招聘网站收到资料前需要你逐岗确认。',
      ),
      buttons(action(profile.filename ? '更换简历' : '选择 PDF', () => file.click())),
    );
    if (profile.filename) banner.lastChild.prepend(action('核对简历', edit));
    body.append(banner, snippets());
    const mode = select('岗位方向', ['综合推荐', ...data.topics]);
    const manual = input('官网岗位链接', '可选，粘贴这三家公司的官方职位详情链接', 360);
    const refresh = action(
      '查找实习岗位',
      async () => {
        notice('正在匿名查看招聘官网并核对详情，通常需要几十秒…', true);
        const next = await call('search', { term: mode.value, url: manual.value.trim() });
        if (!dialog.open) return;
        show(next);
        notice('本轮核对 ' + next.found + ' 个详情。' + next.warnings.join(' · '), next.found > 0);
      },
      'solid',
    );
    body.append(
      heading(
        '全国实习岗位',
        '检索商汤、字节跳动、联影医疗的公开职位，按简历关键词排序。仅标注页面上的申请入口，最终资格以官网为准。',
      ),
      box('apply-search', mode, manual, refresh),
    );
    const rows = data.rows;
    const bucket = (r) => (r.state ? '已操作' : r.issues.length ? '需核对' : '可准备');
    const tabs = buttons(),
      cards = box('apply-list');
    body.append(tabs, cards);
    function switchTo(group) {
      tabs.replaceChildren();
      for (const name of ['可准备', '需核对', '已操作']) {
        const count = rows.filter((r) => bucket(r) === name).length;
        tabs.append(
          action(name + ' ' + count, () => switchTo(name), group === name ? 'solid' : 'ghost'),
        );
      }
      cards.replaceChildren();
      for (const job of rows.filter((r) => bucket(r) === group)) {
        const details = el('details');
        details.append(el('summary', '查看官网要求与岗位描述'), el('pre', job.description));
        const card = box(
          'apply-card',
          el('small', job.company + ' · ' + job.checked + ' 核对'),
          el('h3', job.title),
          el('p', job.info),
        );
        if (job.skills.length)
          card.append(el('p', '简历交集  ' + job.skills.join(' · '), 'apply-skills'));
        if (job.conditions.length) card.append(el('p', job.conditions.join('\n'), 'apply-conditions'));
        if (job.state || job.issues.length) card.append(el('b', job.state || job.issues.join(' · ')));
        const menu = buttons(
          link('官网详情 ↗', job.url),
          link('语音模拟面试 ↗', '/career#practice-' + job.job_id),
        );
        for (const s of (lib?.sessions || []).filter((x) => x.job_id === job.job_id))
          menu.append(link('练习 #' + s.id, '/career#' + s.id));
        if (group === '可准备' && profile.filename) {
          const choices = data.accounts.filter((r) => r.site === job.company);
          const account = select(
            '投递账号',
            choices.map((r) => r.alias),
          );
          if (choices.length) menu.append(account);
          menu.append(
            action(
              '准备网申',
              async () => {
                const selected = choices[account.selectedIndex];
                const preview = [
                  job.company + ' · ' + job.title,
                  job.info,
                  job.url,
                  '账号 ' + (selected?.alias || '新建独立账号'),
                  profile.filename,
                  ...Object.entries(profile.fields).map(([k, v]) => k + '  ' + (v || '待补充')),
                ];
                if (
                  !(await confirmView(
                    '核对本机投递草稿',
                    '打开独立 Edge 窗口。此步不会写入表单或上传简历。已打开该账号时，请先关闭对应 Edge 窗口。',
                    el('pre', preview.join('\n')),
                    '打开申请窗口',
                  ))
                )
                  return;
                show(
                  await call('start', {
                    url: job.url,
                    revision: profile.revision,
                    account: selected?.id,
                  }),
                );
              },
              'solid',
            ),
          );
        }
        card.append(details, menu);
        cards.append(card);
      }
      if (!cards.children.length)
        cards.append(
          el(
            'p',
            rows.length ? '这组暂时没有岗位。' : '点击「查找实习岗位」开始。只会发送公开岗位关键词。',
          ),
        );
    }
    switchTo(rows.some((r) => bucket(r) === '可准备') || !rows.length ? '可准备' : bucket(rows[0]));
  }
  function edit() {
    const p = data.profile;
    const controls = {};
    const grid = box('tool-pair');
    for (const [k, v] of Object.entries(p.fields)) {
      const n = input(k, k === '毕业时间' ? 'YYYY-MM' : '请核对', 80);
      n.value = v;
      controls[k] = n;
      grid.append(field(k, n));
    }
    body.replaceChildren(
      heading('核对投递资料', '仅保存在本机。修改这里的字段不会修改 PDF 附件，请对照原件确认内容一致。'),
      el('b', p.filename),
      grid,
      buttons(
        action('返回岗位', () => show()),
        action(
          '保存投递资料',
          async () => {
            const fields = Object.fromEntries(
              Object.entries(controls).map(([k, n]) => [k, n.value.trim()]),
            );
            show(await call('save', { fields, revision: p.revision }));
            notice('已保存到本机，未发送给任何网站。', true);
          },
          'solid',
        ),
      ),
    );
    dialog.scrollTop = 0;
  }
  show(data);
}
