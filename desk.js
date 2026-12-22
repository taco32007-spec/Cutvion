// Loaded before the main script. Functions run once the editor has initialized.
let transfers=[],notes={},loadedNotes=false,allJobs=[]
function element(tag,text){
 const node=document.createElement(tag)
 if(text!=null)node.textContent=text
 return node
}
function action(text,onclick){
 const btn=element('button',text)
 btn.type='button';btn.className='tiny';btn.onclick=onclick
 return btn
}
function showServices(kind){
 $('channels').hidden=['local','drive'].includes(kind)
 const box=$('services');box.replaceChildren();$('copyNotice').textContent=''
 if(['local','drive'].includes(kind))return
 const catalogs={
  youtube:[
   ['YouTube Studio','https://studio.youtube.com/'],
   ['Google Takeout','https://takeout.google.com/'],
   ['Tube Snip','https://tubesnip.com/youtube-clip-cutter']],
  twitch:[
   ['Clipr','https://clipr.gg/twitch-clip-downloader'],
   ['Clipsey','https://clipsey.com/']],
  anime:[
   ['РуАниме · RUTUBE','https://rutube.ru/feeds/anime/'],
   ['Кинопоиск','https://www.kinopoisk.ru/lists/movies/genre--anime/?b=top'],
   ['Reanimedia','https://www.youtube.com/channel/UCpCM_ZJ47EbTwjYvYVb27PA'],
   ['Аниме на русском','https://www.youtube.com/channel/UCJ1MQEq1KYkaogKFQZqn_dw'],
   ['Re:Zero · RUTUBE','https://rutube.ru/video/44a91a97173677838beb62036d8510a5/']],
  online:[['VK Видео','https://vkvideo.ru/'],['RUTUBE','https://rutube.ru/']]
 }
 const instructions={
  youtube:t('Свои ролики можно выгрузить из Studio или Takeout. Для отдельного фрагмента есть Tube Snip. Вернись сюда и выбери видеофайл.','Export your videos from Studio or Takeout, or a segment from Tube Snip. Then choose the video file here.'),
  twitch:t('Вставь ссылку на запись или клип ниже. Если импорт не удался, попробуй сохранить клип через Clipr или Clipsey и выбери файл.','Paste a VOD or clip below. For clips you can also use Clipr or Clipsey, then select the saved file.'),
  anime:t('Ищи русскую дорожку в карточке серии. Кинопоиск — только каталог. Для монтажа нужен свой файл или доступная запись с разрешением на использование.','Check for Russian audio. Kinopoisk is a catalog only. Import an authorized file or public episode.'),
  online:t('Нужна открытая страница конкретного видео. Закрытые записи и трансляции не поддерживаются.','Paste a public video page. Private and live streams are unsupported.')
 }
 box.append(element('b',t('Внешние сервисы ↗','External services ↗')),element('p',instructions[kind]))
 for(const [name,url] of catalogs[kind]){
  const a=element('a',name+' ↗');a.target='_blank';a.rel='noopener noreferrer';a.href=url;box.append(a)
 }
 box.append(element('p',t('Ссылку вставляешь сам. Проверь условия стороннего сайта.','Paste the link yourself. Check third-party terms.')))
}
function initDesk(){
 setupTikTok()
 $('jump').onclick=()=>$('planner').scrollIntoView({behavior:'smooth'})
 $('copySource').onclick=async()=>{
  const input=$('link')
  if(!input.value||!input.checkValidity()){input.focus();return}
  try{await navigator.clipboard.writeText(input.value);$('copyNotice').textContent=t('Скопировано','Copied')}
  catch{input.select();$('copyNotice').textContent=t('Скопируй выделенный текст','Copy selected text')}
 }
 $('saveLines').onclick=async()=>{
  try{
   const value=lines()
   if(value.some((x,i)=>x.end<=x.start||x.start<0||x.end>player.duration+.1||i&&value[i-1].end>x.start))throw Error()
   await writeNote(clipPath,{cues:value})
   $('editMsg').textContent=t('Текст сохранён. Для нового видео нажми «Экспорт MP4».','Saved. Export MP4 to render the changes.')
  }catch{$('editMsg').textContent=t('Не сохранено. Проверь времена и подключение.','Check timing and connection.')}
 }
 window.deskReady=fetch('/health').then(r=>r.json()).then(data=>{
  transfers=data.transfers||[]
  $('server').textContent=data.media?'● '+t('Свободно ','Free ')+(data.freeMB/1024).toFixed(1)+' GB':t('Не найден FFmpeg','FFmpeg missing')
 }).catch(()=>{$('server').textContent=t('Нет связи','Offline')})
}
async function loadNotes(){
 await window.deskReady
 const r=await fetch('/drafts',{cache:'no-store'})
 if(!r.ok)throw Error()
 notes=await r.json();loadedNotes=true
}
function noteFor(j,i){
 const id=j.id+'/'+i
 return notes[id]??={post:j.clips[i].post||'',state:'draft',platform:'Shorts',planned:null,views:null,retention:[]}
}
const saving=new Map()
function writeNote(id,changes){
 const task=(saving.get(id)||Promise.resolve()).catch(()=>{}).then(async()=>{
  const r=await fetch('/drafts/'+id,{method:'PUT',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify({...notes[id],...changes})})
  if(!r.ok)throw Error()
  notes[id]=await r.json();updatePlan()
 })
 saving.set(id,task)
 return task
}
const labels=()=>({draft:t('Черновик','Draft'),ready:t('Готово','Ready'),published:t('Опубликовано','Published')})
function updatePlan(){
 const items=allJobs.flatMap(j=>j.clips.map((c,i)=>({id:j.id+'/'+i,...noteFor(j,i)})))
 items.sort((a,b)=>(a.planned||'z').localeCompare(b.planned||'z'))
 const plan=$('plan');plan.replaceChildren()
 const names=labels()
 plan.append(element('small',Object.keys(names).map(k=>names[k]+' · '+items.filter(x=>x.state===k).length).join('   /   ')))
 for(const x of items){
  const title=(x.planned||'').replace('T',' ').slice(0,16)+' · '+x.platform+' · '+names[x.state]+' · '+x.post.slice(0,55)
  plan.append(action(title,()=>document.getElementById(x.id)?.scrollIntoView({behavior:'smooth'})))
 }
}
function jobTools(article,j,finished){
 if(j.parts)article.append(element('p',t('Готово ','Completed ')+j.clips.length+t(' из ',' of ')+j.parts))
 if(j.resumable){
  const resume=action(j.parts&&j.clips.length<j.parts?t('Продолжить с клипа №','Resume at clip ')+(j.clips.length+1):t('Продолжить обработку','Resume processing'),async()=>{
   resume.disabled=true
   try{
    const r=await fetch('/resume/'+j.id,{method:'POST',headers})
    if(!r.ok)throw Error()
    article.dataset.finished='false'
    last='';await refresh()
   }catch{resume.disabled=false;resume.textContent=t('Повторить попытку','Retry')}
  })
  article.append(resume)
 }else if(j.reason==='interrupted'){
  article.append(element('p',t('Исходник не сохранился. Для новой серии добавь видео заново.','Source unavailable. Add the video again to start a new series.')))
 }
 if(!finished){
  if(j.current)article.append(element('small',t('Клип ','Clip ')+j.current+' / '+j.parts+' '))
  const cancel=action(t('Остановить','Stop'),async()=>{
   try{
    const r=await fetch('/cancel/'+j.id,{method:'POST',headers})
    if(!r.ok)throw Error()
    cancel.disabled=true;cancel.textContent=t('Остановка после этапа','Stopping after current step')
   }catch{cancel.textContent=t('Проверить ещё раз','Try again')}
  })
  article.append(cancel)
 }else if(j.clips.length){
  seriesTools(article,j)
  const pack=element('a',t('Скачать серию · ZIP','Download series · ZIP'))
  pack.href='/pack/'+j.id
  article.append(pack,element('small',t('Исходные клипы, описания, план и SRT. Правки видео экспортируй в редакторе.','Original clips, posts, plan and SRT. Export edited videos separately.')))
 }
}
function field(parent,title,node){
 const label=element('label',title)
 label.append(node);parent.append(label);return node
}
function select(entries,value){
 const box=element('select')
 for(const [id,title] of Object.entries(entries))box.add(new Option(title,id))
 box.value=value;return box
}
function clipTools(card,j,i,copy){
 const id=j.id+'/'+i,c=j.clips[i],note=noteFor(j,i)
 card.id=id;copy.maxLength=2200
 const details=element('details');details.className='box'
 details.append(element('summary',t('План и статистика','Plan & statistics')))
 const platform=field(details,t('Площадка ','Platform '),select({Shorts:'YouTube Shorts',TikTok:'TikTok',Reels:'Reels',Telegram:'Telegram',VK:'VK'},note.platform))
 const state=field(details,t('Статус ','Status '),select(labels(),note.state))
 const date=field(details,t('Когда опубликовать · местное время','Planned time · local'),element('input'))
 date.type='datetime-local';date.value=(note.planned||'').slice(0,16)
 const views=field(details,t('Просмотры за первые сутки','First 24 hours · views'),element('input'))
 views.type='number';views.min=0;views.value=note.views??''
 const retention=field(details,t('Удержание в % через равные интервалы','Retention % at equal intervals'),element('input'))
 retention.placeholder='100 82 71 60 42';retention.value=note.retention.join(' ')
 const heat=element('div'),stats=element('small')
 details.append(heat,stats)
 function measure(){
  const points=retention.value.trim()?retention.value.trim().split(/[ ,;]+/).map(Number):[]
  heat.replaceChildren()
  const valid=points.length<=100&&points.every(v=>Number.isFinite(v)&&v>=0&&v<=100)
  if(!valid){stats.textContent=t('До 100 значений от 0 до 100','Up to 100 values between 0 and 100');return null}
  heat.className=points.length?'heat':''
  for(const n of points){
   const bar=element('span');bar.style.background='hsl('+n*1.45+' 72% 54%)';bar.title=n+'%';heat.append(bar)
  }
  let drop=0,at=0
  points.forEach((v,k)=>{if(k&&points[k-1]-v>drop){drop=points[k-1]-v;at=k}})
  const history=Object.entries(notes).filter(([k,x])=>k!==id&&x.state==='published'&&x.platform===platform.value&&x.views!=null).map(([,x])=>x.views).sort((a,b)=>a-b)
  const forecast=history.length>=5?t('Ориентир за сутки по прошлым публикациям','Historical 24h range')+' ('+history.length+'): '+history[Math.floor(history.length*.25)]+'–'+history[Math.floor(history.length*.75)]:t('Для ориентира нужны просмотры 5 опубликованных роликов этой площадки.','Enter 5 published results for this platform to see a range.')
  stats.textContent=(drop?t('Наибольший спад к ','Largest drop by ')+Math.round(c.duration*at/(points.length-1))+' s · −'+drop.toFixed(1)+' п.п. · ':'')+forecast
  return points
 }
 retention.oninput=platform.onchange=measure;measure()
 const comments=field(details,t('Комментарии по одному на строку · анализ на устройстве','Comments, one per line · local analysis'),element('textarea'))
 comments.maxLength=30000
 const analysis=element('small')
 comments.oninput=()=>{
  const rows=comments.value.split(/\n/).filter(s=>s.trim())
  const counts=new Map()
  for(const row of rows)for(const word of new Set(row.toLowerCase().match(/[\p{L}]{5,}/gu)||[]))counts.set(word,(counts.get(word)||0)+1)
  analysis.textContent=t('Вопросов','Questions')+' · '+rows.filter(s=>s.includes('?')).length+' / '+rows.length+' · '+[...counts].sort((a,b)=>b[1]-a[1]).slice(0,5).map(([k,n])=>k+' ×'+n).join(', ')
 }
 details.append(analysis)
 const result=element('small')
 const save=action(t('Сохранить черновик','Save notes'),async()=>{
  const values=measure()
  if(!values||!views.checkValidity()||!date.checkValidity()){details.open=true;return}
  try{
   await writeNote(id,{post:copy.value,state:state.value,platform:platform.value,planned:date.value||null,views:views.value===''?null:Number(views.value),retention:values})
   result.textContent=t('Сохранено в Cutvion','Saved in Cutvion')
  }catch{result.textContent=t('Не удалось сохранить','Could not save')}
 })
 const check=element('small')
 function verify(){
  const warnings=[]
  if(!copy.value.trim())warnings.push(t('нет описания','no description'))
  if(!copy.value.includes('#'))warnings.push(t('нет хештегов','no hashtags'))
  if(!c.sub)warnings.push(t('нет субтитров','no captions'))
  if(c.duration>60)warnings.push(t('дольше минуты','over 60 seconds'))
  check.textContent='9:16 · '+c.duration+' s · '+(warnings.join(' · ')||t('описание, теги и субтитры на месте','description, tags and captions present'))
 }
 card.oninput=()=>{result.textContent=t('Есть правки · сохрани черновик','Unsaved changes');verify()};verify()
 card.append(save,result,details,check)
 transferControls(card,id,copy,result)
 if(transfers.includes("tiktok"))seriesTools(card,j,i)
 if(navigator.share&&navigator.canShare){
  const share=action(t('Подготовить к отправке','Prepare to share'),async()=>{
   share.disabled=true
   try{
    const r=await fetch('/media/'+id);if(!r.ok)throw Error()
    const file=new File([await r.blob()],'Cutvion-'+(i+1)+'.mp4',{type:'video/mp4'})
    if(!navigator.canShare({files:[file]}))throw Error()
    share.textContent=t('Поделиться видео ↗','Share video ↗')
    share.onclick=async()=>{try{await navigator.share({files:[file]})}catch(e){if(e.name!=='AbortError')result.textContent=t('Скачай MP4 вручную','Download the MP4')}}
   }catch{result.textContent=t('Скачай MP4 и отправь через приложение.','Download the MP4 and share manually.')}
   finally{share.disabled=false}
  })
  card.append(share)
 }
}

function transferControls(card,id,copy,result){
 const names={youtube:'YouTube · '+t('приватное видео','private video'),tiktok:'TikTok · '+t('входящие','inbox'),telegram:'Telegram · '+t('личный чат','private chat')}
 for(const kind of transfers){
  const button=action(names[kind],async()=>{
   if(!confirm(t('Отправить исходный MP4 из этой карточки в ','Send original MP4 from this card to ')+names[kind]+'? '+(kind==='tiktok'?t('Описание нужно вставить отдельно.','Paste caption separately.'):t('Будет добавлено описание из карточки.','Includes the current caption.'))))return
   button.disabled=true
   try{
    const r=await fetch('/transfer/'+id+'/'+kind,{method:'POST',headers:{...headers,'X-Confirm-Send':kind,'Content-Type':'application/json'},body:JSON.stringify({post:copy.value})})
    if(!r.ok||!(await r.json()).accepted)throw Error()
    result.textContent=t('Передано. Проверь приложение.','Transferred. Check the app.')
   }catch{result.textContent=t('Нет подтверждения. Проверь приложение перед повтором.','Unconfirmed. Check destination before retrying.')}
   finally{button.disabled=false}
  })
  card.append(button)
 }
}

async function setupTikTok(){
 const status=$('ttText'),actions=$('ttActions')
 const answer=new URLSearchParams(location.search).get('tiktok')
 if(answer){$('tt').open=true;window.history.replaceState(null,'','/')}
 const call=async path=>{
  const r=await fetch('/auth/tiktok/'+path,{method:path==='status'?'GET':'POST',headers:{'X-Cutvion':'1'},cache:'no-store'})
  if(!r.ok)throw Error()
  return r.json()
 }
 try{
  const data=await call('status')
  const ready=data.ready&&data.callback===location.origin+'/auth/tiktok/callback'
  $('ttUri').value=data.callback||location.origin+'/auth/tiktok/callback'
  if(ready&&!data.direct){
   actions.append(action(t('Подключить прямую публикацию','Enable Direct Post'),async()=>{
    try{location.assign((await call('start?direct=true')).url)}catch{status.textContent=t('Ошибка входа TikTok','TikTok login failed')}
   }))
  }
  if(data.connected){
   $('ttBadge').textContent=t('Подключено','Connected')
   status.textContent=data.direct?t('Прямая публикация подключена. В тестовом режиме видео видны только тебе.','Direct Post enabled. Test posts are private.'):t('Доступны входящие. Для прямой публикации нужно разрешение video.publish.','Inbox available. Direct Post requires video.publish.')
   if(answer==='failed'||answer==='ok'&&!data.direct)status.textContent+=t(' Право прямой публикации не получено.',' Direct Post permission not granted.')
   actions.append(action(t('Отключить TikTok','Disconnect TikTok'),async()=>{
    if(!confirm(t('Отключить аккаунт от Cutvion?','Disconnect TikTok?')))return
    try{
     const r=await call('disconnect')
     if(!r.revoked)alert(t('Доступ удалён в Cutvion. Проверь разрешения в TikTok.','Local access removed. Check permissions in TikTok.'))
     location.reload()
    }catch{status.textContent=t('Не удалось отключить','Disconnect failed')}
   }))
  }else if(data.manual){
   $('ttBadge').textContent=t('Задан токен','Token configured')
   status.textContent=t('Используется токен сервера. Для смены аккаунта убери CUTVION_TIKTOK_TOKEN.','Remove CUTVION_TIKTOK_TOKEN to switch accounts.')
  }else if(!ready){
   $('ttBadge').textContent=t('Нужна настройка','Setup required')
   status.textContent=t('Сначала нужны ключи приложения TikTok. До подключения можно отправить MP4 через «Поделиться».','App keys required. You can still share MP4 files.')
   $('ttSetup').hidden=false
  }else{
   status.textContent=answer==='failed'?t('Доступ не получен. Проверь разрешение video.upload и повтори вход.','Authorization failed. Check video.upload and retry.'):t('Вход на сайте TikTok. Разреши отправку видео во входящие.','Authorize inbox uploads on TikTok.')
   actions.append(action(t('Войти через TikTok','Sign in with TikTok'),async()=>{
    try{location.assign((await call('start')).url)}catch{status.textContent=t('Не удалось открыть TikTok','Cannot start login')}
   }))
  }
 }catch{status.textContent=t('Проверь соединение и обнови страницу','Refresh to check connection')}
}

function seriesTools(article,j,part=null){
 const box=element('section'),panel=element('div'),status=element('small')
 box.className='series';status.setAttribute('role','status')
 const open=action(part!==null?t('Выложить этот клип в TikTok','Post this clip to TikTok'):t('Выложить все в TikTok','Post all to TikTok')+' · '+j.clips.length,async()=>{
  if(!transfers.includes('tiktok')){
   $('tt').open=true;$('tt').scrollIntoView();return
  }
  open.disabled=true;panel.replaceChildren();status.textContent=t('Проверяю аккаунт…','Checking account…')
  try{
   const r=await fetch('/series/'+j.id,{headers,cache:'no-store'})
   if(!r.ok)throw Error()
   const {creator,sent}=await r.json()
   if(part!==null&&!creator){
    status.textContent=t('В разделе TikTok подключи прямую публикацию. Пока можно отправить клип во входящие.','Enable Direct Post under TikTok, or send to inbox.')
    panel.append(action(t('Настройки TikTok','TikTok settings'),()=>{$('tt').open=true;$('tt').scrollIntoView()}))
    return
   }
   const mode=creator?'direct':'inbox'
   const records=sent.filter(row=>row[1]===mode)
   const pending=records.filter(row=>row[2]==='pending').map(row=>row[0]+1)
   const ids=j.clips.map((_,i)=>i).filter(i=>(part===null||part===i)&&!records.some(row=>row[0]===i))
   status.textContent=''
   if(pending.length)panel.append(element('p',t('Проверь в TikTok. Пропущены клипы с неизвестным результатом № ','Check TikTok. Skipped unconfirmed clips #')+pending.join(', ')))
   if(!ids.length){status.textContent=t('Новых клипов для отправки нет.','No new clips to send.');return}
   let visibility
   if(creator){
    panel.append(element('b',creator.creator_nickname+' · @'+creator.creator_username))
    const levels={PUBLIC_TO_EVERYONE:t('Все','Everyone'),MUTUAL_FOLLOW_FRIENDS:t('Друзья','Friends'),FOLLOWER_OF_CREATOR:t('Подписчики','Followers'),SELF_ONLY:t('Только я','Only me')}
    visibility=select({'':t('Кто увидит видео?','Who can watch?'),...Object.fromEntries(creator.privacy_level_options.map(k=>[k,levels[k]||k]))},'')
    panel.append(visibility,element('small',t('Только для нерекламных видео. Комментарии, дуэты и сшивание отключены. Проверь клипы и описания ниже. Публикуя, ты принимаешь условия TikTok об использовании музыки.','Non-commercial videos only. Comments, Duet and Stitch disabled. Review videos and captions below. By posting you agree to TikTok’s Music Usage Confirmation.')))
    const long=ids.filter(i=>j.clips[i].duration>creator.max_video_post_duration_sec)
    if(long.length){status.textContent=t('Слишком длинные клипы № ','Clips exceed duration limit #')+long.map(i=>i+1).join(', ');return}
   }else panel.append(element('p',t('Прямая публикация недоступна. Во входящие TikTok можно передать до 5 клипов за раз без описаний. Опубликуй их в приложении.','Direct Post unavailable. Send up to 5 clips without captions to your TikTok inbox, then publish in TikTok.')))
   const queue=creator?ids:ids.slice(0,5)
   const stop=action(t('Остановить после клипа','Stop after clip'),()=>{stopped=true;stop.disabled=true})
   let stopped=false
   stop.hidden=true
   const send=action((creator?t('Опубликовать','Publish'):t('Во входящие TikTok','Send to TikTok inbox'))+' · '+queue.length,async()=>{
    if(creator&&!visibility.value)return
    const target=creator?'@'+creator.creator_username+' · '+visibility.selectedOptions[0].textContent:t('Входящие TikTok','TikTok inbox')
    const cards=article.closest('article').querySelectorAll('.clips>div')
    const items=queue.map(i=>({i,post:creator?(cards[i]?.querySelector('textarea')?.value??noteFor(j,i).post):''}))
    if(items.some(x=>x.post.length>2200)){status.textContent=t('Сократи описания до 2200 символов.','Limit captions to 2200 characters.');return}
    if(!confirm(target+'\n'+t('Отправить исходные MP4 по порядку? Клипы № ','Send original MP4 files in order? Clips #')+queue.map(i=>i+1).join(', ')+'\n'+t('Оставь вкладку открытой.','Keep this tab open.')))return
    open.disabled=send.disabled=true;stop.hidden=false
    const del=article.closest('article').querySelector('.row button')
    if(del)del.disabled=true
    if(visibility)visibility.disabled=true
    let count=0
    try{
     for(const {i,post} of items){
      if(stopped)break
      status.textContent=t('Отправка ','Sending ')+(count+1)+' / '+items.length
      const response=await fetch('/series/'+j.id+'/'+i+'/'+mode,{method:'POST',headers:{...headers,'X-Confirm-Send':mode,'Content-Type':'application/json'},body:JSON.stringify({post,username:creator?.creator_username,privacy:visibility?.value})})
      if(!response.ok||!(await response.json()).accepted)throw Error(String(response.status))
      count++
     }
     status.textContent=t('Передано на обработку в TikTok — ','Submitted to TikTok for processing — ')+count+' / '+items.length+t('. Проверь результат в приложении.','. Check the app for results.')
    }catch(e){status.textContent=(e.message==='429'?t('Лимит TikTok. Повтори позже. ','TikTok limit. Try later. '):t('Отправка остановлена. Проверь TikTok. ','Stopped. Check TikTok. '))+t('Передано — ','Submitted — ')+count}
    finally{stop.hidden=true;open.disabled=false;if(del)del.disabled=false}
   })
   if(visibility){send.disabled=true;visibility.onchange=()=>send.disabled=!visibility.value}
   panel.append(send,stop)
  }catch{status.textContent=t('Нет связи с сервером. Повтори позже.','Server unavailable. Retry later.')}
  finally{open.disabled=false}
 })
 box.append(open,panel,status);article.append(box)
}
