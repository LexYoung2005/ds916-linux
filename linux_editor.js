/* Linux adapter for the existing DS916 Theme Builder UI. No USB access here. */
const linuxHistory = {};
let linuxToken = '', linuxValues = {}, linuxConnected = false, linuxDirty = false;

function linuxTheme() {
  return {name:$('themeName').value.trim()||'MyTheme', width:CW, height:CH, background:'#111114',
    backgroundImage:backData?.data||null, backgroundImageName:backData?.name||null,
    sensorMap:{}, themeColors, visibleSensors:[...visibleSensors],
    customFonts:Object.entries(fontFiles).map(([family,f])=>({family,filename:f.name,data:f.data})),
    elements:elems.map(el=>{const copy={...el};delete copy.file;delete copy._pil_image;return copy;})};
}

async function linuxAPI(path, theme=null) {
  const response = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json','X-DS916-Token':linuxToken},
    body:JSON.stringify(theme ? {theme} : {})});
  if (!response.ok) {const data=await response.json();throw new Error(data.error||'操作失败');}
  return response;
}

pVal = function(key) {
  const value=linuxValues[key];
  if (value===null||value===undefined) return '--';
  const unit=SEN[key]?.u;
  return typeof value==='number' ? (['%','W','°C','RPM','MHz'].includes(unit)?value.toFixed(0):value.toFixed(1)) : String(value);
};

async function linuxRefresh(rebuild=false) {
  const state=await (await fetch('/api/state')).json();
  for(const [key,value] of Object.entries(state.values)) {
    if(typeof value==='number') {const points=linuxHistory[key]??=[];points.push(value);if(points.length>240)points.shift();}
  }
  linuxToken=state.token;linuxValues=state.values;linuxConnected=state.connected;
  if (rebuild) {
    for (const key of Object.keys(SEN)) if(!TIME_KEYS.has(key)) delete SEN[key];
    for (const sensor of state.catalog) {
      SEN[sensor.key]={l:sensor.label,u:sensor.unit,s:state.values[sensor.key]??null,max:sensor.maximum,cat:sensor.category};
      visibleSensors.add(sensor.key);FULL_PALETTE_KEYS.add(sensor.key);
    }
    const aliases={GPU_TEMP:'GPU0_TEMP',GPU_USAGE:'GPU0_USAGE',GPU_POWER:'GPU0_POWER',VRAM_USED:'GPU0_VRAM_USED',VRAM_USAGE:'GPU0_VRAM_USAGE'};
    for (const [alias,key] of Object.entries(aliases)) SEN[alias]={...SEN[key],l:SEN[key].l+'（兼容旧主题）'};
    buildPalette();
  }
  for (const [key,value] of Object.entries(state.values)) if(SEN[key]) SEN[key].s=value;
  $('linuxStatus').textContent=(state.connected?'● Linux 实时数据':'● 等待副屏服务')+' · 屏幕：'+state.active_name;
  $('linuxStatus').style.color=state.connected?'#4fc87a':'#e0894b';
  // Keep static/design objects untouched while the user is dragging or typing.
  for (const el of elems) if(['text','bar','ring','linegraph'].includes(el.type)) renderEl(el);
}

async function linuxSave() {
  try {await linuxAPI('/api/draft',linuxTheme());linuxDirty=false;toast('草稿已保存，副屏未改变');}
  catch(error){toast(error.message,5000);}
}

async function linuxApply() {
  try {
    await linuxAPI('/api/apply',linuxTheme());linuxDirty=false;
    toast('主题已应用到副屏；驱动和方向设置保持不变',4000);
  } catch(error){toast(error.message,6000);}
}

async function linuxRestore() {
  try {await linuxAPI('/api/restore');toast('副屏已恢复原始 DS916；当前编辑草稿仍保留',4500);}
  catch(error){toast(error.message,5000);}
}

async function linuxDefault() {
  if(linuxDirty && !confirm('载入 DS916 模板会替换当前未保存的编辑，是否继续？'))return;
  loadThemeJson(await (await fetch('/api/default')).json());
  for(const key of Object.keys(SEN))if(!TIME_KEYS.has(key))visibleSensors.add(key);
  buildPalette();linuxDirty=true;
}

// Time is independent of network/sensor polling and aligned to second boundaries.
function linuxTickClock() {
  for(const el of elems) if(['clock','date','weekday'].includes(el.type)) renderEl(el);
  setTimeout(linuxTickClock,1000-Date.now()%1000+5);
}

let linuxPreviewClose=null;
async function linuxNativePreview() {
  try {
    if(linuxPreviewClose)linuxPreviewClose();
    toast('正在启动动态实屏预览…');
    const response=await linuxAPI('/api/preview-session',linuxTheme());
    const session=await response.json();
    const modal=document.createElement('div');modal.className='mbg';
    const content=document.createElement('div');content.className='modal';content.style.maxWidth='95vw';content.style.width='95vw';content.style.boxSizing='border-box';
    const heading=document.createElement('h2');heading.textContent='动态实屏预览 · 6 FPS（尚未应用到副屏）';
    const image=document.createElement('img');image.alt='动态实屏预览';image.src=session.url;image.style.cssText='width:100%;max-width:100%;max-height:72vh;display:block;object-fit:contain';
    const close=document.createElement('button');close.className='btn';close.textContent='关闭预览';
    linuxPreviewClose=()=>{image.removeAttribute('src');modal.remove();linuxPreviewClose=null;};
    close.onclick=()=>linuxPreviewClose?.();
    content.append(heading,image,close);modal.append(content);document.body.append(modal);
  } catch(error){toast(error.message,6000);}
}

importSensorList = async function(){try{await linuxRefresh(true);toast('已刷新 Linux CPU、双 GPU、内存和电源传感器');}catch(error){toast(error.message);}};
openSensorMap = function(){toast('Linux 按传感器名称绑定，无需填写 HWiNFO 索引；从左侧选择传感器即可。',5000);};
importZip = async function(){throw new Error('此 Linux 版请导入 .ds916theme 文件；图片/GIF 会直接嵌入主题。');};

async function linuxBoot() {
  const top=$('topbar');
  top.style.height='auto';top.style.minHeight='52px';top.style.flexWrap='wrap';top.style.padding='8px';top.style.overflowX='visible';
  document.querySelector('.logo').textContent='DS916 LINUX';
  for(const [selector,text] of [['button[onclick="exportTheme()"]','导出主题'],['button[onclick="importTheme()"]','导入主题'],
      ['button[onclick="importSensorList()"]','刷新传感器'],['button[onclick="loadBack()"]','背景 PNG / JPG / GIF'],
      ['button[onclick="loadImgLayer()"]','添加图片'],['button[onclick="openSensorMap()"]','绑定说明']]) {
    const element=document.querySelector(selector);if(element)element.textContent=text;
  }
  document.querySelector('button[onclick="openAiGenerate()"]')?.remove();
  for(const [text,action,primary] of [['载入 DS916 模板',linuxDefault,false],['保存草稿',linuxSave,false],
      ['实屏预览',linuxNativePreview,false],['应用到副屏',linuxApply,true],['恢复原 DS916',linuxRestore,false]]) {
    const control=document.createElement('button');control.className=primary?'btn primary':'btn';control.textContent=text;control.onclick=action;top.append(control);
  }
  const state=document.createElement('div');state.id='linuxStatus';state.style.cssText='padding:6px 10px;font-size:11px;background:#18181c;border-bottom:1px solid #2a2a35';
  state.textContent='正在读取 Linux 传感器…';top.after(state);
  await linuxRefresh(true);
  loadThemeJson(await (await fetch('/api/draft')).json());
  for(const sensor of (await (await fetch('/api/state')).json()).catalog)visibleSensors.add(sensor.key);
  buildPalette();setTimeout(()=>chZoom(0),150);
  for(const name of ['addElem','deleteEl','clearAll','loadThemeJson','sp']) {
    const original=window[name];window[name]=function(...args){const result=original.apply(this,args);linuxDirty=true;return result;};
  }
  $('canvas').addEventListener('pointerdown',()=>{linuxDirty=true;});
  $('pb').addEventListener('change',()=>{linuxDirty=true;});
  $('themeName').addEventListener('input',()=>{linuxDirty=true;});
  linuxTickClock();
  setInterval(()=>linuxRefresh(false).catch(()=>{$('linuxStatus').textContent='编辑服务连接中断，请刷新页面';}),1500);
  window.addEventListener('beforeunload',event=>{if(linuxDirty){event.preventDefault();event.returnValue='';}});
  toast('Linux 实时传感器已连接；编辑后点击“应用到副屏”',5000);
}

linuxBoot().catch(error=>toast('编辑器启动失败：'+error.message,8000));
