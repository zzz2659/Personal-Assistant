'use strict';
// Keep credentials only in the open form. A blank key on edit reuses the server-side key.
const customDialog=$('customDialog'),preset=$('preset'),urlField=$('providerUrl'),keyField=$('providerKey');
let editing=null,formVersion=0,found=[];
function feedback(message='',error=false){
 $('customStatus').textContent=message;
 $('customStatus').classList.toggle('error',error)
}
function pending(value){
 $('customFields').disabled=$('saveProvider').disabled=$('removeProvider').disabled=value
}
function clearFound(){
 found=[];$('foundModels').replaceChildren();$('discoverBox').hidden=true;$('modelFilter').value='';feedback()
}
function resetConnection(){
 keyField.value='';$('modelIds').value='';clearFound();
 keyField.placeholder=editing?.has_key?'已保存，留空沿用原密钥':/^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])([:/]|$)/i.test(urlField.value)?'本机服务可留空':'粘贴此服务商的 API 密钥'
}
preset.onchange=()=>{
 urlField.value=preset.value;urlField.readOnly=!!preset.value;
 $('providerName').value=preset.value?preset.selectedOptions[0].textContent:'';
 resetConnection()
};
urlField.oninput=resetConnection;
keyField.oninput=clearFound;
async function openProvider(id){
 closeMenus();
 const version=++formVersion;
 try{
  const data=await request('v1/providers');
  if(version!==formVersion||customDialog.open)return;
  if(data.locked)throw Error('无法读取加密配置，请检查当前 Windows 账户。');
  editing=data.providers.find(p=>p.id===id);
  if(id&&!editing)throw Error('服务商已移除，请刷新页面。');
  $('customTitle').textContent=editing?'编辑模型':'添加模型';
  $('presetRow').hidden=!!editing;$('removeProvider').hidden=!editing;
  if(editing){
   $('providerName').value=editing.name;urlField.value=editing.base_url;urlField.readOnly=true;
   resetConnection();$('modelIds').value=editing.models.join(', ')
  }else{
   preset.replaceChildren(new Option('自定义 · OpenAI 兼容',''));
   for(const [name,url] of Object.entries(data.presets))preset.add(new Option(name,url));
   preset.onchange()
  }
  pending(false);customDialog.showModal();customDialog.scrollTop=0;
  (editing?$('providerName'):preset).focus()
 }catch(e){
  if($('prefs').open){$('providerResult').textContent=e.message;$('providerResult').classList.add('error')}
  else fail(e)
 }
}
$('addProvider').onclick=$('addFromPrefs').onclick=()=>openProvider();
$('customCancel').onclick=()=>customDialog.close();
customDialog.onclose=()=>{formVersion++;editing=null;keyField.value='';clearFound()};
function selection(){
 return new Set($('modelIds').value.split(/[\s,，]+/).filter(Boolean))
}
function renderFound(){
 const term=$('modelFilter').value.toLowerCase(),selected=selection(),container=$('foundModels');
 container.replaceChildren();
 for(const id of found.filter(m=>m.toLowerCase().includes(term)).slice(0,150)){
  const label=document.createElement('label'),box=document.createElement('input');
  box.type='checkbox';box.checked=selected.has(id);box.value=id;
  box.onchange=()=>{
   const ids=selection();
   if(box.checked)ids.add(id);else ids.delete(id);
   $('modelIds').value=[...ids].join(', ')
  };
  label.append(box,id);container.append(label)
 }
 if(!container.childElementCount)container.textContent='没有匹配的模型'
}
$('modelFilter').oninput=renderFound;
$('modelFilter').onkeydown=e=>{if(e.key==='Enter')e.preventDefault()};
$('modelIds').oninput=()=>{
 const ids=selection();
 for(const box of $('foundModels').querySelectorAll('input'))box.checked=ids.has(box.value)
};
function connection(){
 return {id:editing?.id,base_url:urlField.value.trim(),key:keyField.value.trim()}
}
$('discover').onclick=async()=>{
 if(!urlField.reportValidity())return;
 const version=formVersion,body=connection();clearFound();pending(true);feedback('正在获取模型列表…');
 try{
  const result=await request('v1/providers/discover',body);
  if(version!==formVersion)return;
  found=result.models;$('discoverBox').hidden=false;renderFound();
  feedback('找到 '+found.length+' 个模型。'+(found.length>150?'显示前 150 个，可搜索全部。':'')+'请勾选文本对话模型。')
 }catch(e){
  if(version===formVersion)feedback(e.message+' 支持手动填写模型 ID。',true)
 }finally{if(version===formVersion)pending(false)}
};
async function changeProvider(remove){
 const version=formVersion,body=remove?{id:editing.id}:{...connection(),name:$('providerName').value.trim(),models:[...selection()]};
 if(!remove&&!body.models.length){feedback('请先勾选或输入模型 ID。',true);$('modelIds').focus();return}
 pending(true);feedback('正在保存…');
 try{
  const result=await request('v1/providers/'+(remove?'remove':'save'),body);
  if(version!==formVersion){await sync();return}
  // Invalidate an older /state poll before updating the menu.
  providerVersion++;
  const providers=(state.providers||[]).filter(p=>p.id!==(remove?body.id:result.id));
  if(!remove){
   providers.push(result);model='custom:'+result.id+':'+result.models[0];localStorage.setItem('pa.model',model)
  }
  state.providers=providers;
  state.models=state.models.filter(id=>!customId(id)).concat(providers.flatMap(p=>p.models.map(id=>'custom:'+p.id+':'+id)));
  models();controls();customDialog.close();
  if(!remove&&$('prefs').open)$('prefs').close();
  if(remove&&customId(model)===body.id)hint('服务商已移除，请重新选择模型。');
  else hint();
  notify(remove?'已移除服务商，历史记录已保留':'已选择 '+display(model));
  await sync()
 }catch(e){if(version===formVersion)feedback(e.message,true)}
 finally{if(version===formVersion)pending(false)}
}
$('customForm').onsubmit=e=>{e.preventDefault();changeProvider(false)};
$('removeProvider').onclick=()=>{
 if(window.confirm('移除「'+editing.name+'」的配置和本机密钥？聊天记录会保留。'))changeProvider(true)
};
