// Included inside the shared wizard only for the Huawei server profile.
Object.assign(STR, {
  docTitle: {en: "TouchTrace · Huawei Calibration", zh: "TouchTrace · 华为 / 鸿蒙校准"},
  brandSub: {en: "Huawei · Benchmark setup", zh: "华为 / 鸿蒙 · 测试校准"},
  s_phone_lede: {
    en: "Connect the phone and computer to the same LAN. Open the link in Huawei Browser and keep this page visible throughout calibration.",
    zh: "手机与电脑连接同一局域网，用华为浏览器打开下方链接。校准期间保持竖屏、屏幕常亮，不切换浏览器的全屏模式或工具栏。"
  },
  s_phone_scan: {en: "Scan or type the URL in Huawei Browser. No iOS Shortcuts needed.", zh: "扫码或在华为浏览器中输入网址，无需安装 iOS 快捷指令。"},
  autoHint: {en: "Screen mapping reuses saved calibration. Upload a screenshot for the first measurement or when choosing to remeasure.", zh: "屏幕定位默认复用已有校准，首次测量或选择重新测量时上传截图。"},
  s_viewport_title: {en: "Locate the Huawei screen", zh: "定位华为手机屏幕"},
  s_viewport_lede: {en: "Reuse saved screen mapping or the cached screenshot to align browser and screen coordinates.", zh: "默认读取已保存的屏幕坐标校准或截图缓存，直接继续，无需重复上传。"},
  huawei_viewport_reuse: {en: "Use saved calibration and continue", zh: "使用上次校准并继续"},
  huawei_viewport_fresh: {en: "Remeasure with a new screenshot", zh: "重新截图测量"},
  huawei_viewport_reused: {en: "Saved screen mapping restored", zh: "已复用上次屏幕坐标校准"},
  huawei_viewport_help_title: {en: "First measurement / new screenshot", zh: "首次测量 / 重新上传截图"},
  huawei_upload_help: {
    en: "1. Wait for the orange square on the phone. 2. Take a normal full-screen screenshot using your phone's screenshot shortcut. 3. On the same phone page, tap Upload calibration screenshot and select that image. Do not crop, scroll-capture or compress it. 4. Back on the computer, press Measure. Keep the browser layout unchanged.",
    zh: "① 等手机网页出现橙色方块。② 用手机自己的截屏操作，截取当前整屏。③ 在同一个手机网页下方点击「上传校准截图」，选择刚截的原图。④ 回电脑点击「测量」。不要裁剪、长截图或压缩；保持浏览器布局不变。"
  },
  huawei_finish_title: {en: "Huawei hardware calibration", zh: "完成华为硬件校准"},
  huawei_finish_help: {en: "Leave the phone unlocked and manually open your benchmark screen. Confirm below to settle the camera. No iOS Home gesture or autonomous agent will run.", zh: "保持手机解锁，手动打开你要测试的界面，再点击下方按钮检查摄像头就绪。本入口不自动执行返回桌面手势，也不启动微信任务或界面学习。"},
  huawei_finish_button: {en: "Confirm camera readiness", zh: "确认摄像头就绪"},
  huawei_ready: {en: "Huawei hardware is ready", zh: "华为测试硬件已就绪"},
  huawei_task_next: {en: "After readiness is confirmed, keep this server running. In another terminal, enter the project folder and run <code>uv run --no-dev touchtrace huawei-task</code>. Type a natural-language task, such as ‘Open Settings and stop’. No Studio or messaging app is required.", zh: "确认就绪后，保留当前服务。在新的 PowerShell 中进入项目目录，运行 <code>uv run --no-dev touchtrace huawei-task</code>，再输入自然语言任务，例如「打开设置，然后停止」。不需要 Studio 或微信。"},
  huawei_camera_link: {en: "Adjust camera separately", zh: "单独调整相机"},
  huawei_error: {en: "Not completed. Check the error below and retry.", zh: "尚未完成，请根据下方报错处理后重试。"},
});

Object.assign(STR, {
  nav_cameraalign: {en: "Align camera view", zh: "相机画面对齐"},
  huawei_alignment_title: {en: "Align the camera view", zh: "对齐手机与摄像头画面"},
  huawei_alignment_help: {en: "Use the horizontal and vertical guides to make the phone edges roughly parallel to the grid. Aim the lens straight at the screen, keep all screen corners visible, and adjust focus or reflections as needed. The guides are optional; continue when the view looks suitable.", zh: "参考水平线和垂直线，让手机长边、短边与网格大致平行。镜头尽量正对屏幕，四角完整可见，并按需调整清晰度和反光。不需要完全贴合网格，画面合适后即可继续。"},
  huawei_alignment_mapping: {en: "The following camera calibration measures the mapping. Model views are then rectified into screen coordinates, so image positions match touch positions. These preview guides are not sent to the model.", zh: "后续相机校准会测量映射，程序再把模型看到的画面拉正到屏幕坐标，使看图位置与点击位置一致。这里的参考线仅用于预览，不会传给模型。"},
  huawei_alignment_reuse: {en: "If you are keeping an existing arm calibration, adjust only the camera. Moving the phone or arm calls for full calibration.", zh: "若要沿用已有机械臂校准，只调整摄像头。手机或机械臂位置改变后，请走完整校准流程。"},
  huawei_camera_grid: {en: "Alignment guides", zh: "显示对齐参考线"},
  huawei_camera_opacity: {en: "Guide opacity", zh: "参考线透明度"},
  huawei_camera_rotate: {en: "Rotate preview 90°", zh: "旋转预览 90°"},
  nav_preview: {en: "View camera", zh: "查看与调整画面"},
  huawei_camera_title: {en: "Adjust the camera", zh: "单独调整相机"},
  huawei_camera_help: {en: "Preview the current camera without reconnecting hardware or clearing calibration. If you need to refocus or moved the camera, start the short camera calibration below. Phone setup and arm mapping are reused.", zh: "先查看当前摄像头画面，不重连设备、不清除校准。需要重新自动对焦，或移动了相机位置、角度时，再进入下方的相机校准流程。沿用已有手机坐标和机械臂映射。"},
  huawei_camera_limits: {en: "Keep the phone and arm fixed. If either moved, use full hardware setup. Starting camera calibration invalidates readiness; complete validation and any navigation checks shown afterwards. Preview alone changes no calibration state.", zh: "手机和机械臂必须保持原位；它们若移动过，请做完整校准。开始相机校准后，需要完成后续验证和页面提示的导航确认。只查看预览不会改变校准状态。"},
  huawei_camera_preview: {en: "Refresh preview", zh: "刷新预览画面"},
  huawei_camera_live: {en: "Live preview", zh: "连续预览"},
  huawei_camera_start: {en: "Start camera-only calibration", zh: "开始相机单独校准"},
  huawei_camera_back: {en: "Back to hardware setup", zh: "返回硬件主页"},
});

if (CAMERA_ONLY) Object.assign(STR, {
  docTitle: {en: "TouchTrace · Camera adjustment", zh: "TouchTrace · 相机单独调整"},
  brandSub: {en: "Huawei · Camera adjustment", zh: "华为 / 鸿蒙 · 相机调整"},
});

function huaweiAlignmentGuides() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.id = "huaweiAlignmentGrid";
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-hidden", "true");
  svg.style.cssText = "position:absolute;inset:0;width:100%;height:100%;pointer-events:none;opacity:.65";
  for (let p = 10; p < 100; p += 10) {
    for (const vertical of [false, true]) {
      for (const outline of [true, false]) {
        const line = document.createElementNS(ns, "line");
        const coordinates = vertical ? [p, 0, p, 100] : [0, p, 100, p];
        ["x1", "y1", "x2", "y2"].forEach((key, i) => line.setAttribute(key, coordinates[i]));
        line.setAttribute("stroke", outline ? "#10252b" : p === 50 ? "#ffcc72" : "#9df6ff");
        line.setAttribute("stroke-width", outline ? "3" : p === 50 ? "1.8" : "1");
        line.setAttribute("vector-effect", "non-scaling-stroke");
        svg.appendChild(line);
      }
    }
  }
  return svg;
}

function huaweiCameraPreview(ctx) {
  const c = card("");
  c.appendChild(note("info", t(CAMERA_ONLY ? "huawei_camera_help" : "huawei_alignment_help")));
  c.appendChild(note("info", t(CAMERA_ONLY ? "huawei_camera_limits" : "huawei_alignment_reuse")));
  c.appendChild(note("info", t("huawei_alignment_mapping")));
  const st = document.createElement("div"); c.appendChild(st);
  const area = document.createElement("div"); area.style.cssText = "display:flex;justify-content:center;margin:16px 0"; c.appendChild(area);
  const stage = document.createElement("div"); stage.id = "huaweiCameraStage"; stage.hidden = true;
  stage.style.cssText = "position:relative;max-width:100%;border-radius:10px;overflow:hidden;background:#10252b"; area.appendChild(stage);
  const image = document.createElement("img"); image.alt = "Camera preview";
  image.id = "huaweiCameraImage"; image.style.cssText = "display:block;max-width:100%;max-height:560px;width:auto;height:auto"; stage.appendChild(image);
  const grid = huaweiAlignmentGuides(); stage.appendChild(grid);
  const guides = document.createElement("div"); guides.style.cssText = "display:flex;flex-wrap:wrap;align-items:center;gap:12px 20px;margin:14px 0"; c.appendChild(guides);
  const showLabel = document.createElement("label"); showLabel.style.cssText = "display:inline-flex;align-items:center;gap:8px";
  const show = document.createElement("input"); show.type = "checkbox"; show.id = "huaweiShowGuides"; show.checked = true;
  show.onchange = () => { grid.style.display = show.checked ? "block" : "none"; };
  showLabel.append(show, document.createTextNode(t("huawei_camera_grid"))); guides.appendChild(showLabel);
  const opacityLabel = document.createElement("label"); opacityLabel.style.cssText = "display:inline-flex;align-items:center;gap:8px";
  const opacity = document.createElement("input"); opacity.type = "range"; opacity.id = "huaweiGuideOpacity";
  opacity.min = "15"; opacity.max = "100"; opacity.value = "65"; opacity.style.width = "100px";
  opacity.oninput = () => { grid.style.opacity = Number(opacity.value) / 100; };
  opacityLabel.append(document.createTextNode(t("huawei_camera_opacity")), opacity); guides.appendChild(opacityLabel);
  const controls = document.createElement("div"); controls.style.cssText = "display:flex;align-items:center;flex-wrap:wrap;gap:12px"; c.appendChild(controls);
  const preview = document.createElement("button"); preview.className = "btn"; preview.textContent = t("huawei_camera_preview"); preview.id = "huaweiRefreshCamera"; controls.appendChild(preview);
  const params = new URLSearchParams(location.search);
  const supplied = Number(params.get("camera_index") ?? STATUS.camera_index ?? "0");
  const index = Number.isInteger(supplied) && supplied >= 0 && supplied <= 63 ? supplied : 0;
  let latestRaw = null, previewTurns = 0;
  function drawPreview(raw) {
    const rotation = STATUS.steps?.rotation || "";
    const base = rotation.includes("CCW") ? 3 : rotation.includes("CW") ? 1 : rotation.includes("180") ? 2 : 0;
    const turns = (base + previewTurns) % 4;
    const canvas = document.createElement("canvas");
    canvas.width = turns % 2 ? raw.height : raw.width; canvas.height = turns % 2 ? raw.width : raw.height;
    const draw = canvas.getContext("2d");
    draw.translate(canvas.width / 2, canvas.height / 2); draw.rotate(turns * Math.PI / 2);
    draw.drawImage(raw, -raw.width / 2, -raw.height / 2);
    image.src = canvas.toDataURL("image/jpeg", .9); stage.hidden = false;
  }
  const rotate = document.createElement("button"); rotate.className = "btn"; rotate.id = "huaweiRotatePreview";
  rotate.textContent = t("huawei_camera_rotate"); controls.appendChild(rotate);
  rotate.onclick = () => { previewTurns = (previewTurns + 1) % 4; if (latestRaw) drawPreview(latestRaw); };
  let busyPreview = false;
  async function refresh() {
    if (busyPreview || !ctx.active()) return;
    busyPreview = true; preview.disabled = true; st.replaceChildren();
    try {
      const result = await api("GET", `/api/camera-preview/${index}`, null, 15000);
      if (!ctx.active()) return;
      if (!result.ok || !result.body.image) throw new Error(msg(result));
      const raw = new Image();
      await new Promise((resolve, reject) => {
        raw.onload = resolve; raw.onerror = () => reject(new Error("Could not decode camera preview"));
        raw.src = "data:image/jpeg;base64," + result.body.image;
      });
      if (!ctx.active()) return;
      latestRaw = raw; drawPreview(raw);
    } catch (error) {
      if (ctx.active()) st.appendChild(note("err", error.message));
    } finally { busyPreview = false; preview.disabled = false; }
  }
  preview.onclick = refresh;
  const liveLabel = document.createElement("label"); liveLabel.style.cssText = "display:inline-flex;align-items:center;gap:8px";
  const live = document.createElement("input"); live.type = "checkbox"; live.checked = true;
  live.id = "huaweiLivePreview"; liveLabel.append(live, document.createTextNode(t("huawei_camera_live"))); controls.appendChild(liveLabel);
  const timer = setInterval(() => { if (live.checked && !document.hidden && !WORKING) refresh(); }, 1500);
  _stopHooks.push(() => clearInterval(timer));
  const wrap = shell({title: t(CAMERA_ONLY ? "huawei_camera_title" : "huawei_alignment_title"), cards: [c]});
  wrap.appendChild(footer(ctx, {back: !CAMERA_ONLY, primary: {label: t(CAMERA_ONLY ? "huawei_camera_start" : "cont"), onClick: () => ctx.next()}}));
  if (CAMERA_ONLY) {
    const back = document.createElement("a"); back.href = "/setup-huawei"; back.textContent = t("huawei_camera_back"); back.style.cssText = "display:block;margin-top:18px"; wrap.appendChild(back);
  }
  refresh(); return wrap;
}

Object.assign(STR, {
  nav_phoneprep: {en: "Prepare HarmonyOS", zh: "准备鸿蒙系统"},
  nav_navigation: {en: "System capabilities", zh: "系统能力配置"},
  huawei_prep_title: {en: "Prepare your HarmonyOS phone", zh: "准备鸿蒙 6.1 手机"},
  huawei_prep_help: {en: "Target: Huawei Enjoy 90 Pro Max / HarmonyOS 6.1. Keep portrait orientation and a fixed brightness; during tasks, use the existing double-tap then swipe-up wake action when needed. No helper app, ADB or HDC is used. Choose navigation mode before calibration; do not change it afterwards.", zh: "目标设备：畅享 90 Pro Max / 鸿蒙 6.1。保持竖屏、固定亮度，测试期间息屏后，可使用已有的“双击屏幕 → 上划”唤醒动作。不安装辅助 App，不使用 ADB 或 HDC。请在校准前确定导航方式，校准后不要切换。"},
  huawei_prep_nav: {en: "In Settings → System → System navigation, choose the mode you intend to test. For three-button navigation, keep the bar visible and its position fixed. Screen changes caused by navigation require recalibration.", zh: "在「设置 → 系统 → 系统导航」中选择测试要用的导航方式。若用三键导航，请保持导航栏显示、位置固定。切换导航方式导致网页布局变化后，需要重新校准。"},
  huawei_optional: {en: "System screenshots and clipboard sync remain unconfigured: a screenshot shortcut alone does not upload an image to the computer. Manual upload is used only for calibration. Models receive camera observation instead.", zh: "系统截图和剪贴板同步暂不配置：截屏快捷键本身不能把图片传给电脑。网页手动上传只用于校准，模型观察仍使用摄像头。"},
  huawei_nav_title: {en: "Configure and verify system navigation", zh: "配置并验证系统导航"},
  huawei_nav_help: {en: "Match the mode already selected on the phone. Saving settings clears previous verification. Open a harmless page on the phone, test one action, then confirm ONLY if the phone actually performed it. Each verified action becomes available to the model independently.", zh: "选择与手机当前设置一致的导航方式。保存设置会清除旧的动作验证。先在手机打开一个可安全退出的页面，逐项执行动作，观察手机或下方摄像头画面，确认正确后才启用给模型。三项可以独立验证，不需要的可留为未验证。"},
  huawei_mode: {en: "Phone navigation mode", zh: "手机当前导航方式"},
  huawei_mode_none: {en: "Not needed yet (all system navigation disabled)", zh: "暂不需要（系统导航全部禁用）"},
  huawei_mode_gestures: {en: "Gesture navigation", zh: "手势导航"},
  huawei_mode_buttons: {en: "Three-button navigation", zh: "三键导航"},
  huawei_side: {en: "Back gesture edge", zh: "返回手势起始边"},
  huawei_left: {en: "Left", zh: "左侧"}, huawei_right: {en: "Right", zh: "右侧"},
  huawei_button_help: {en: "Button centers as fractions of the WHOLE screen (0.01–0.99). Defaults are examples, not detected positions. Adjust to your phone before testing.", zh: "三键中心位置用整块屏幕的比例表示（0.01–0.99）。默认数字只是示例，未自动检测；请按手机实际按键位置调整，再执行测试。"},
  huawei_save: {en: "Save navigation settings", zh: "保存导航设置"},
  huawei_saved: {en: "Settings saved. Test and confirm the actions you need.", zh: "设置已保存，请测试并确认你需要的动作。"},
  huawei_test_home: {en: "Test Home", zh: "测试返回桌面"},
  huawei_test_back: {en: "Test Back", zh: "测试返回上一级"},
  huawei_test_recent: {en: "Test recent tasks", zh: "测试最近任务"},
  huawei_confirm: {en: "I observed this action succeed — enable it", zh: "我已观察到此动作正确完成，启用该能力"},
  huawei_unverified: {en: "Unverified", zh: "未验证"}, huawei_verified: {en: "Verified", zh: "已验证"},
  huawei_scope: {en: "Camera observation, basic touch tools and individually verified Huawei navigation actions are available through MCP. Force-quit, automatic unlock, system screenshot retrieval and clipboard sync remain unavailable. No autonomous benchmark runtime is started.", zh: "可通过 MCP 使用摄像头、基础触控和已逐项验证的华为导航动作。清理应用、自动解锁、系统截图回传和剪贴板同步仍不可用。此入口不会自动启动 benchmark 任务。"},
});

function huaweiPhonePrep(ctx) {
  const c = card("");
  c.appendChild(note("info", t("huawei_prep_help")));
  c.appendChild(note("info", t("huawei_prep_nav")));
  c.appendChild(note("info", t("huawei_optional")));
  const st = document.createElement("div"); c.appendChild(st);
  const wrap = shell({title: t("huawei_prep_title"), cards: [c]});
  const actions = footer(ctx, {back: true, primary: {id: "go", label: t("cont")}});
  wrap.appendChild(actions);
  const button = actions.querySelector("#go");
  runAction(ctx, button, st, {
    busy: t("working"),
    call: async () => {
      const current = await api("GET", "/api/huawei/capabilities");
      if (!current.ok) return current;
      return api("POST", "/api/huawei/capabilities", {...current.body.settings, preparation_confirmed: true});
    },
    onOk: () => {}, err: r => msg(r),
  });
  return wrap;
}

function huaweiNavigation(ctx) {
  const initial = STATUS.phone_capabilities || {settings: {navigation: "unconfigured", back_side: "left", button_y: .97, back_x: .25, home_x: .5, recent_x: .75, screen_awake: true}, verified: {}};
  const c = card(""); c.appendChild(note("info", t("huawei_nav_help")));
  const form = document.createElement("div");
  form.style.cssText = "display:grid;gap:12px;margin:20px 0";
  function select(label, choices, value) {
    const row = document.createElement("label"); row.textContent = label + " ";
    const input = document.createElement("select");
    input.style.cssText = "padding:9px;max-width:100%;background:var(--card2);color:var(--txt);border:1px solid var(--line2);border-radius:8px";
    choices.forEach(([value, text]) => { const option = document.createElement("option"); option.value = value; option.textContent = text; input.appendChild(option); });
    input.value = value; row.appendChild(input); form.appendChild(row); return input;
  }
  const mode = select(t("huawei_mode"), [["unconfigured", t("huawei_mode_none")], ["gestures", t("huawei_mode_gestures")], ["buttons", t("huawei_mode_buttons")]], initial.settings.navigation);
  const side = select(t("huawei_side"), [["left", t("huawei_left")], ["right", t("huawei_right")]], initial.settings.back_side);
  const fields = {};
  const buttonHelp = note("info", t("huawei_button_help")); form.appendChild(buttonHelp);
  for (const [key, label] of [["button_y", "Y"], ["back_x", "Back X"], ["home_x", "Home X"], ["recent_x", "Recent X"]]) {
    const row = document.createElement("label"); row.textContent = label + " ";
    const input = document.createElement("input"); input.type = "number"; input.min = ".01"; input.max = ".99"; input.step = ".005";
    input.value = initial.settings[key]; input.style.cssText = "width:90px;padding:8px;border-radius:8px";
    row.appendChild(input); form.appendChild(row); fields[key] = input;
  }
  c.appendChild(form);
  const save = document.createElement("button"); save.className = "btn"; save.textContent = t("huawei_save"); save.id = "huaweiSaveNavigation"; c.appendChild(save);
  const st = document.createElement("div"); c.appendChild(st);
  const image = document.createElement("img"); image.style.cssText = "display:none;max-width:100%;max-height:400px;margin:16px auto;border-radius:8px"; image.alt = "Post-navigation camera view"; c.appendChild(image);
  const tests = document.createElement("div"); tests.className = "actions"; c.appendChild(tests);
  const confirm = document.createElement("button"); confirm.className = "btn"; confirm.hidden = true; confirm.textContent = t("huawei_confirm"); c.appendChild(confirm);
  const summary = document.createElement("div"); c.appendChild(summary);
  let pending = null, saved = true, verified = initial.verified, nextButton = null;
  const buttons = {};
  for (const [action, label] of [["home_screen", "huawei_test_home"], ["go_back", "huawei_test_back"], ["recent_apps", "huawei_test_recent"]]) {
    const button = document.createElement("button"); button.className = "btn"; button.textContent = t(label); tests.appendChild(button); buttons[action] = button;
    button.onclick = async () => {
      if (WORKING || !saved) return;
      pending = null; confirm.hidden = true; st.replaceChildren(); image.style.display = "none";
      setWorking(true); refresh();
      try {
        const r = await api("POST", "/api/huawei/navigation/test", {action}, 60000);
        if (!ctx.active()) return;
        if (!r.ok) { st.appendChild(note("err", msg(r))); return; }
        pending = {action, test_id: r.body.test_id}; confirm.hidden = false;
        if (r.body.jpeg) { image.src = "data:image/jpeg;base64," + r.body.jpeg; image.style.display = "block"; }
        st.appendChild(note("info", t("huawei_confirm")));
      } finally { setWorking(false); refresh(); }
    };
  }
  function refresh() {
    if (nextButton) nextButton.disabled = WORKING || !saved;
    Object.values(buttons).forEach(button => { button.disabled = WORKING || !saved || mode.value === "unconfigured"; });
    save.disabled = WORKING; confirm.disabled = WORKING;
    mode.disabled = WORKING; side.disabled = WORKING;
    Object.values(fields).forEach(input => { input.disabled = WORKING; input.parentElement.hidden = mode.value !== "buttons"; });
    side.parentElement.hidden = mode.value !== "gestures"; buttonHelp.hidden = mode.value !== "buttons";
    summary.replaceChildren();
    for (const action of Object.keys(buttons)) {
      const line = document.createElement("p"); line.style.cssText = "margin-top:10px;font-size:13px";
      line.textContent = buttons[action].textContent + ": " + t(verified[action] ? "huawei_verified" : "huawei_unverified"); summary.appendChild(line);
    }
  }
  form.onchange = () => { saved = false; pending = null; confirm.hidden = true; refresh(); };
  save.onclick = async () => {
    if (WORKING) return;
    setWorking(true); refresh(); st.replaceChildren();
    try {
      const settings = {...initial.settings, navigation: mode.value, back_side: side.value};
      Object.entries(fields).forEach(([key, input]) => { settings[key] = Number(input.value); });
      const r = await api("POST", "/api/huawei/capabilities", settings);
      if (!ctx.active()) return;
      if (!r.ok) { st.appendChild(note("err", msg(r))); return; }
      STATUS.phone_capabilities = r.body;
      saved = true; verified = r.body.verified; pending = null; confirm.hidden = true;
      st.appendChild(note("ok", t("huawei_saved")));
    } finally { setWorking(false); refresh(); }
  };
  confirm.onclick = async () => {
    if (WORKING || !pending) return;
    setWorking(true); refresh();
    try {
      const r = await api("POST", "/api/huawei/navigation/confirm", pending);
      if (!ctx.active()) return;
      if (!r.ok) { st.appendChild(note("err", msg(r))); return; }
      STATUS.phone_capabilities = r.body;
      verified = r.body.verified; pending = null; confirm.hidden = true;
    } finally { setWorking(false); refresh(); }
  };
  const wrap = shell({title: t("huawei_nav_title"), cards: [c]});
  const actions = footer(ctx, {back: true, primary: {label: t("cont"), onClick: () => saved ? ctx.next() : false}});
  nextButton = actions.querySelector("button.primary"); wrap.appendChild(actions);
  refresh(); return wrap;
}

function huaweiViewport(ctx) {
  const content = card("");
  let fresh = false;
  const details = document.createElement("details");
  const heading = document.createElement("summary");
  heading.textContent = t("huawei_viewport_help_title");
  details.appendChild(heading);
  const help = document.createElement("p");
  help.textContent = t("huawei_upload_help");
  details.appendChild(help);
  content.appendChild(details);
  const st = document.createElement("div");
  const wrap = shell({n: 5, title: t("s_viewport_title"), lede: t("s_viewport_lede"), cards: [content, st]});
  const actions = footer(ctx, {back: true, primary: {id: "go", label: t("huawei_viewport_reuse")}});
  const remeasure = document.createElement("button");
  remeasure.className = "btn ghost";
  remeasure.textContent = t("huawei_viewport_fresh");
  remeasure.onclick = () => {
    if (WORKING || !ctx.active()) return;
    fresh = true;
    details.open = true;
    actions.querySelector("#go").textContent = t("s_viewport_btn");
    st.innerHTML = "";
    st.appendChild(note("info", t("huawei_upload_help")));
  };
  actions.insertBefore(remeasure, actions.querySelector("#go"));
  wrap.appendChild(actions);
  runAction(ctx, actions.querySelector("#go"), st, {
    busy: t("s_viewport_busy"),
    prepare: () => api("POST", "/api/bridge/switch", {mode: "calibrate", phase: "screenshot_cal"}),
    prepareError: () => t("s_viewport_warn"),
    call: () => api("POST", "/api/calibrate/viewport-shift", {fresh}, 40000),
    onOk: r => st.appendChild(note("ok", t(r.body?.reused ? "huawei_viewport_reused" : "s_viewport_ok"))),
    err: r => { details.open = true; return `${t("huawei_error")} ${msg(r)}`; },
  });
  return wrap;
}

function huaweiFinish(ctx) {
  const content = card("");
  content.appendChild(note("info", t("huawei_finish_help")));
  content.appendChild(note("info", t("huawei_scope")));
  content.appendChild(note("info", t("huawei_task_next")));
  const camera = document.createElement("a"); camera.href = "?camera=1";
  camera.textContent = t("huawei_camera_link"); camera.className = "btn"; camera.style.marginTop = "16px"; content.appendChild(camera);
  const st = document.createElement("div");
  content.appendChild(st);
  const wrap = shell({n: STEPS.length, title: t("huawei_finish_title"), cards: [content]});
  const actions = footer(ctx, {back: true, primary: {id: "go", label: t("huawei_finish_button")}});
  wrap.appendChild(actions);
  const button = actions.querySelector("#go");
  if (STATUS.ready) {
    st.appendChild(note("ok", t("huawei_ready")));
    button.disabled = true;
  }
  button.onclick = async () => {
    if (WORKING || !ctx.active()) return false;
    setWorking(true); busy(button, true, t("working"));
    st.replaceChildren();
    try {
      const r = await api("POST", "/api/ready");
      if (!r.ok || !r.body?.ok) throw new Error(msg(r));
      const deadline = Date.now() + 45000;
      while (ctx.active() && Date.now() < deadline) {
        const status = await api("GET", "/api/status", null, 5000);
        if (!status.ok) throw new Error(msg(status));
        STATUS = status.body;
        if (STATUS.ready) {
          st.appendChild(note("ok", t("huawei_ready")));
          return true;
        }
        await sleep(1000);
      }
      throw new Error(t("s_finish_err"));
    } catch (error) {
      if (ctx.active()) st.appendChild(note("err", error.message));
      return false;
    } finally {
      busy(button, false); setWorking(false);
      button.disabled = !!STATUS.ready;
    }
  };
  return wrap;
}
