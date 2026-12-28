'use strict';

function profilePicker({ action, select, list, buttons, copy, notice }, target) {
  const host = box('profile-picker');
  const start = action('从资料库选取', async () => {
    const { rows } = await list('profile');
    const usable = rows.filter((r) => !r.stale && r.group !== '待补充');
    if (!usable.length) throw Error('请先在求职资料库新增或核对资料。');
    const choice = select(
      '选择常用资料',
      usable.map((r) => r.group === r.title ? r.group : r.group + ' · ' + r.title),
    );
    const preview = el('p', usable[0].text);
    choice.onchange = () => {
      preview.textContent = usable[choice.selectedIndex].text;
    };
    const use = action(
      target ? '加入简历要点' : '复制本条',
      async () => {
        const item = usable[choice.selectedIndex];
        if (target && target.value.includes(item.text)) throw Error('已加入本条资料。');
        const latest = (await list('profile')).rows.find((r) => r.id === item.id);
        if (!latest || latest.stale || latest.revision !== item.revision)
          throw Error('资料已更新，请重新选取。');
        if (!target) return copy(latest.text);
        const text = [target.value.trim(), latest.text].filter(Boolean).join('\n');
        if (text.length > target.maxLength) throw Error('加入后将超出字数，请先精简。');
        target.value = text;
        host.replaceChildren(start);
        notice('已加入简历要点。内容仍在本机。', true);
      },
      'primary',
    );
    host.replaceChildren(
      buttons(
        choice,
        use,
        action('收起', () => host.replaceChildren(start)),
      ),
      preview,
    );
  });
  host.append(start);
  return host;
}

async function profilePanel({
  body,
  notice,
  action,
  field,
  select,
  input,
  buttons,
  operate,
  list,
  heading,
  ai,
  copy,
  prefix,
}) {
  let data = await list('profile');
  const file = el('input');
  file.type = 'file';
  file.hidden = true;
  file.id = 'profileImport';
  file.accept = '.pdf,.docx,.txt,.md';
  file.onchange = () => operate(async () => {
    const f = file.files[0];
    file.value = '';
    if (!f) return;
    if (f.size > 5242880) throw Error(errors.large);
    const encoded = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(',')[1]);
      reader.onerror = () => reject(Error(errors.document));
      reader.readAsDataURL(f);
    });
    const preview = await api('resume', { filename: f.name, data: encoded, preview: true });
    reviewImport(f.name, preview);
  });
  function reviewImport(name, {ticket, options, pdf}) {
    const checks = [];
    body.replaceChildren(heading('核对导入内容', name + ' · 仅保存勾选项。请对照原件核实，未识别的内容可手动补充。'));
    const choice = (title, description) => {
      const node = el('input');
      node.type = 'checkbox';
      const label = el('label', '', 'dossier-choice');
      label.append(node, box('', el('b', title), el('p', description)));
      body.append(label);
      return node;
    };
    const attach = pdf && choice('设为当前投递 PDF', data.attachment ? '将替换 ' + data.attachment : name);
    for (const option of options) {
      const title = option.group + (option.id ? ' · 更新' : ' · 新增');
      const changes = Object.entries(option.changes).map(([k, v]) =>
        k + '　' + (option.before[k] ? option.before[k] + ' → ' : '') + v);
      if (option.id && !data.singles.includes(option.group))
        changes.unshift(option.fields[data.schema[option.group][0]]);
      checks.push(choice(title, changes.join('\n')));
    }
    if (!checks.length) body.append(el('p', '没有识别到可新增或更新的字段。'));
    const actions = buttons(action('取消导入', async () => {
      await api('resume', {ticket, cancel: true}).finally(show);
    }));
    if (pdf || checks.length) actions.append(action('确认保存所选内容', async () => {
      const selected = checks.flatMap((c, i) => c.checked ? [i] : []);
      if (!attach?.checked && !selected.length) throw Error('请先勾选要保存的内容。');
      await api('resume', {ticket, confirmed: true, selected, attach: !!attach?.checked});
      data = await list('profile');
      show();
      notice('已更新求职档案。', true);
    }, 'solid'));
    body.append(actions);
    window.scrollTo(0, 0);
  }

  function details(row) {
    const panel = box('dossier-fields');
    for (const key of data.schema[row.group]) {
      if (!row.fields[key]) continue;
      const long = data.long.includes(key);
      const cell = box(long ? 'wide' : '');
      if (key !== row.group) cell.append(el('small', key));
      cell.append(el('p', row.fields[key]));
      panel.append(cell);
    }
    const actions = buttons(action('复制内容', () => copy(row.text), 'ghost'));
    if (row.group !== '基本信息') actions.append(action('按岗位改写', () => rewrite(row), 'ghost'));
    actions.append(action('移除', async () => {
      if (!(await confirmView('移除这条资料？', '会同步更新求职档案，PDF 原件和历史练习保持不变。',
        el('p', row.title), '确认移除'))) return;
      data = await list('profile', {op: 'remove', baseline: data.baseline, ...prefix(row), confirmed: true});
      show();
      notice('已从当前档案移除。', true);
    }, 'ghost'));
    return box('dossier-details', panel, actions);
  }

  function show() {
    body.replaceChildren(
      box('dossier-head', heading('我的求职档案', '每段经历填写一次，投递、岗位筛选和模拟面试共用。'),
        action('从简历导入', () => file.click(), 'solid')),
      file,
      box('dossier-pdf', el('b', '投递附件'), el('span', data.attachment || '尚未设置 PDF'),
        el('small', '可导入 PDF、DOCX、TXT 或 MD，最大 5 MB。修改字段不会改写附件。')),
    );
    for (const group of data.groups) {
      const rows = data.rows.filter(r => r.group === group);
      const single = data.singles.includes(group);
      const first = single && rows[0];
      const label = first ? '编辑' : single ? '填写' : '＋ 添加';
      const edit = action(label, () => editor(group, first), 'ghost');
      edit.setAttribute('aria-label', label + group);
      const section = box('dossier-section', box('dossier-head', el('h3', group), edit));
      for (const row of rows) {
        if (row.stale) section.append(el('small', '附件已变化，请核对并保存。'));
        if (single) {
          section.append(details(row));
          continue;
        }
        const item = el('details', '', 'dossier-item');
        const summary = el('summary', row.title);
        const f = row.fields;
        const period = [f.入学时间 || f.开始时间, f.毕业时间 || f.结束时间].filter(Boolean).join(' – ');
        summary.append(el('small', [f.专业 || f.项目角色, period].filter(Boolean).join(' · ')));
        const content = details(row);
        content.lastChild.prepend(action('编辑', () => editor(group, row), 'primary'));
        item.append(summary, content);
        section.append(item);
      }
      body.append(section);
    }
    if (data.review.length) {
      const archive = el('details', '', 'dossier-archive');
      archive.append(el('summary', '待核对的旧资料 · ' + data.review.length),
        el('p', '这些内容不参与匹配。可复制到对应经历，核对后收起，旧文件仍保留。'));
      for (const row of data.review) {
        const item = el('details');
        item.append(el('summary', row.group + ' · ' + row.title), el('p', row.text),
          buttons(action('复制旧资料', () => copy(row.text)), action('标为已核对', async () => {
            data = await list('profile', {op:'archive', ...prefix(row), baseline:data.baseline, confirmed:true});
            item.remove();
            archive.firstChild.textContent = '待核对的旧资料 · ' + data.review.length;
            if (!data.review.length) archive.remove();
          })));
        archive.append(item);
      }
      body.append(archive);
    }
    window.scrollTo(0, 0);
  }

  function editor(group, row) {
    const grid = box('tool-pair'), controls = {};
    const hints = {毕业时间: 'YYYY-MM', 每周出勤天数: '1 到 7', 实习月数: '1 到 99'};
    const required = data.singles.includes(group) ? '' : data.schema[group][0];
    for (const key of data.schema[group]) {
      const long = data.long.includes(key);
      const control = input(key, hints[key] || (required === key ? '必填' : '选填'), long ? 4000 : 80, long);
      control.value = row?.fields[key] || '';
      controls[key] = control;
      const label = field(key, control);
      if (long) label.classList.add('wide');
      grid.append(label);
    }
    body.replaceChildren(
      heading((row ? '编辑' : '填写') + group, '只填写已核实的信息，保存在本机。'),
      grid,
      buttons(action('返回资料库', show), action('保存资料', async () => {
        const fields = Object.fromEntries(Object.entries(controls).map(([k, n]) => [k, n.value.trim()]));
        if (required && !fields[required]) throw Error('请填写' + required + '。');
        if (!Object.values(fields).some(Boolean)) throw Error('请至少填写一项。');
        data = await list('profile', {op:'save', ...prefix(row), baseline:data.baseline, group, fields});
        show();
        notice(group + '已保存。', true);
      }, 'solid')),
    );
    window.scrollTo(0, 0);
  }
  function rewrite(r) {
    const text = input('选中资料', '核对后再发送', 4000, true),
      needs = input('岗位和改写要求', '填写岗位要求、用途与字数上限', 4000, true);
    text.value = r.text;
    const max = input('字数上限', '选填', 4);
    max.type = 'number';
    max.min = '1';
    max.max = '4000';
    body.replaceChildren(
      heading('按岗位改写', '仅使用本条可编辑正文与下方要求。发送前可预览，结果不会覆盖原文。'),
      field('原文', text),
      field('字数上限', max),
      field('岗位与要求', needs),
      action('返回资料库', show),
      ai(
        'profile',
        () => {
          if (!max.checkValidity() || text.value.length > 4000) throw Error('请检查字数上限，原文最多 4000 字。');
          if (!text.value.trim() || !(needs.value.trim() || max.value)) throw Error('请填写原文、岗位和改写要求。');
          return (
            '请根据下列事实改写，保留分工和数据口径，按要求控制字数。只给可粘贴的成稿。\n已核实材料\n' +
            text.value.trim() +
            '\n岗位和要求\n' +
            (max.value ? '不超过 ' + max.value + ' 字。' : '') + needs.value.trim()
          );
        },
        '预览改写请求',
      ),
    );
    window.scrollTo(0, 0);
  }
  show();
}
