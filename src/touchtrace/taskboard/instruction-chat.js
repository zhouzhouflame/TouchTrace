(() => {
  const el = id => document.getElementById(id);
  let chat = null, sending = false, rendered = "", polling = false;
  const names = {idle:"待开始",starting:"连接中",running:"执行中",stopping:"停止中",stopped:"已停止",completed:"已完成",limit:"步数用完",error:"执行出错",blocked:"未完成"};
  function switchMode(mode) {
    const test = mode === "test";
    el("instructionWorkspace").hidden = !test;
    el("checklistWorkspace").hidden = test;
    for (const [id, selected] of [["instructionTab", test], ["checklistTab", !test]]) {
      el(id).classList.toggle("selected", selected);
      el(id).setAttribute("aria-pressed", String(selected));
    }
    history.replaceState(null, "", test ? "#test" : "#checklist");
  }
  function render() {
    const active = !!chat?.active, hardware = state?.hardware;
    el("instructionSend").disabled = sending || active || !!state?.active || !hardware?.ready;
    el("instructionReset").disabled = sending || active;
    el("instructionStop").disabled = !active || chat?.status === "stopping";
    el("instructionSteps").disabled = active || sending;
    el("instructionStatus").textContent = names[chat?.status] || chat?.status || "待开始";
    el("instructionRound").textContent = `本轮 ${chat?.turns.length || 0} 条指令 · 保留结果与状态摘要`;
    el("instructionHardware").textContent = state?.active ? "清单正在执行，结束后可发送测试指令。" : hardware?.ready ? "硬件已就绪，可以执行指令。" : "硬件尚未就绪。可先填写指令；运行 touchtrace huawei 并完成校准后即可执行。";
    if (chat?.active) el("startBtn").disabled = true;
    const key = `${chat?.round_id}:${chat?.sequence}`;
    if (!chat || key === rendered) return;
    rendered = key;
    const feed = el("instructionFeed"), follow = feed.scrollHeight-feed.scrollTop-feed.clientHeight < 80;
    feed.replaceChildren();
    if (!chat.events.length) {
      const empty = document.createElement("div"); empty.className = "instruction-empty";
      const title = document.createElement("strong"); title.textContent = "从一条指令开始";
      empty.append(title, "这里会显示模型回复、动作、工具反馈和执行结果。"); feed.append(empty);
    }
    for (const event of chat.events) {
      const row = document.createElement("div"), label = document.createElement("small"), text = document.createElement("div");
      row.className = `instruction-event ${event.kind}`;
      label.textContent = `${({user:"你",process:"执行过程",tool:"工具反馈",result:"结果",error:"错误"})[event.kind] || event.kind} · ${new Date(event.time*1000).toLocaleTimeString("zh-CN",{hour12:false})}`;
      text.textContent = event.text; row.append(label, text); feed.append(row);
    }
    if (follow) feed.scrollTop = feed.scrollHeight;
  }
  async function poll() {
    if (polling) return; polling = true;
    try { chat = await api("/api/chat"); render(); }
    catch(error) { el("instructionError").textContent = error.message; }
    finally { polling = false; }
  }
  async function act(action) {
    if (sending && action !== "stop") return;
    const task = el("instructionText").value.trim(), max_steps = Number(el("instructionSteps").value);
    if(action === "send" && (!task || !Number.isInteger(max_steps) || max_steps < 1 || max_steps > 100)) {
      el("instructionError").textContent = "请填写指令，步数设为 1～100 的整数。"; return;
    }
    sending = true; el("instructionError").textContent = ""; render();
    try {
      chat = await api("/api/chat", {method:"POST",body:JSON.stringify({action,...(action === "send" ? {task,max_steps} : {})})});
      if(action === "send" || action === "new_round") el("instructionText").value = "";
      render();
    } catch(error) { el("instructionError").textContent = error.message; }
    finally { sending = false; render(); }
  }
  el("checklistTab").onclick = () => switchMode("checklist");
  el("instructionTab").onclick = () => switchMode("test");
  el("instructionSend").onclick = () => act("send");
  el("instructionReset").onclick = () => act("new_round");
  el("instructionStop").onclick = () => act("stop");
  el("instructionText").addEventListener("keydown", event => {
    if(event.ctrlKey && event.key === "Enter" && !el("instructionSend").disabled) { event.preventDefault(); act("send"); }
  });
  switchMode(location.hash === "#test" ? "test" : "checklist");
  poll(); setInterval(() => { if(!document.hidden) poll(); },1000);
})();
