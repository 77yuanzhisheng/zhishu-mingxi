(() => {
  const robot = '<span class="xiaoxi-robot" aria-hidden="true"><i></i><b></b><em></em></span>';
  const prompts = {
    guide: "请用苏格拉底式提问带我推导当前知识点。先问一个具体的小问题，等我回答后，再根据我的回答追问或提示。每次只问一步，先别给结论。",
    example: "请用一个简短例子解释当前概念，并留一个问题让我自己推一推。",
    practice: "请出一道当前知识点的练习，让我先尝试。",
    proof: "请帮我检查这段证明：\n",
  };

  function makePrompt(context, question) {
    return [
      "你是离散数学学习伴侣「小析」。用中文简洁地回应，先确认学生卡在哪一步，再给可以继续推理的一步提示。",
      "解释概念时用一个具体小例子。检查证明时指出第一处需核对的推导和依据。出练习时只给题目与可选提示，等学生尝试后再讨论解答。",
      `当前学习位置：${context.label}`,
      context.notes && `当前学习内容：${context.notes}`,
      `学生输入：${question}`,
    ].filter(Boolean).join("\n");
  }

  function viewportBounds() {
    const viewport = window.visualViewport;
    const left = (viewport?.offsetLeft ?? 0) + 10;
    const top = (viewport?.offsetTop ?? 0) + 10;
    return {
      left,
      top,
      right: left + (viewport?.width ?? document.documentElement.clientWidth) - 20,
      bottom: top + (viewport?.height ?? window.innerHeight) - 20,
    };
  }

  function place(element, left, top) {
    const bounds = viewportBounds();
    const { width, height } = element.getBoundingClientRect();
    const x = Math.max(bounds.left, Math.min(left, bounds.right - width));
    const y = Math.max(bounds.top, Math.min(top, bounds.bottom - height));
    element.style.position = "fixed";
    element.style.inset = `${y}px auto auto ${x}px`;
  }

  function bindDrag(handle, element, move) {
    const isButton = handle.tagName === "BUTTON";
    let pointer;
    let suppressClick = false;

    handle.addEventListener("pointerdown", (event) => {
      if (!event.isPrimary || event.button !== 0) return;
      const { left, top } = element.getBoundingClientRect();
      pointer = { id: event.pointerId, x: event.clientX, y: event.clientY, left, top, dragging: false };
      suppressClick = false;
    });
    window.addEventListener("pointermove", (event) => {
      if (pointer?.id !== event.pointerId) return;
      const dx = event.clientX - pointer.x;
      const dy = event.clientY - pointer.y;
      if (!pointer.dragging) {
        if (Math.hypot(dx, dy) < 6) return;
        pointer.dragging = true;
        suppressClick = true;
        // 把短按留给原生点击，开始拖动后再捕获指针。
        handle.setPointerCapture(event.pointerId);
        handle.classList.add("xiaoxi-dragging");
      }
      move(pointer.left + dx, pointer.top + dy);
    });
    function finish(event) {
      if (pointer?.id !== event.pointerId) return;
      const tap = isButton && event.type === "pointerup" && event.pointerType === "touch"
        && !pointer.dragging && handle.contains(event.target);
      pointer = null;
      handle.classList.remove("xiaoxi-dragging");
      if (tap) {
        // 触屏轻点只激活一次，随后浏览器合成的点击由捕获监听器拦下。
        suppressClick = true;
        handle.click();
      }
    }
    window.addEventListener("pointerup", finish);
    window.addEventListener("pointercancel", finish);
    handle.addEventListener("lostpointercapture", (event) => {
      if (event.target === handle) finish(event);
    });
    handle.addEventListener("click", (event) => {
      if (!isButton || !suppressClick || event.detail === 0) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      suppressClick = false;
    }, true);

    const steps = { ArrowUp: [0, -16], ArrowDown: [0, 16], ArrowLeft: [-16, 0], ArrowRight: [16, 0] };
    handle.addEventListener("keydown", (event) => {
      if (event.target !== handle || !Object.hasOwn(steps, event.key)) return;
      event.preventDefault();
      const [dx, dy] = steps[event.key];
      const { left, top } = element.getBoundingClientRect();
      move(left + dx, top + dy);
    });
  }

  function enablePositioning(widget, launch, panel) {
    let launcherMoved = false;
    let panelMoved = false;

    function adjustPanel() {
      if (panel.hidden || (!launcherMoved && !panelMoved)) return;
      const box = panel.getBoundingClientRect();
      if (panelMoved) {
        place(panel, box.left, box.top);
        return;
      }
      const anchor = launch.getBoundingClientRect();
      const bounds = viewportBounds();
      const gap = 12;
      if (anchor.left - bounds.left >= box.width + gap) {
        place(panel, anchor.left - box.width - gap, anchor.bottom - box.height);
      } else if (bounds.right - anchor.right >= box.width + gap) {
        place(panel, anchor.right + gap, anchor.bottom - box.height);
      } else {
        const above = anchor.top - bounds.top;
        const below = bounds.bottom - anchor.bottom;
        const top = above >= box.height + gap || above >= below
          ? anchor.top - box.height - gap
          : anchor.bottom + gap;
        place(panel, anchor.right - box.width, top);
      }
    }

    bindDrag(launch, widget, (left, top) => {
      launcherMoved = true;
      place(widget, left, top);
      adjustPanel();
    });
    bindDrag(panel.querySelector(".xiaoxi-drag-handle"), panel, (left, top) => {
      panelMoved = true;
      place(panel, left, top);
    });

    function adjustViewport() {
      const height = window.visualViewport?.height ?? window.innerHeight;
      widget.style.setProperty("--xiaoxi-viewport-height", `${height}px`);
      if (launcherMoved) {
        const { left, top } = widget.getBoundingClientRect();
        place(widget, left, top);
      }
      adjustPanel();
    }
    window.addEventListener("resize", adjustViewport);
    window.visualViewport?.addEventListener("resize", adjustViewport);
    window.visualViewport?.addEventListener("scroll", adjustViewport);
    new ResizeObserver(adjustPanel).observe(panel);
    adjustViewport();
    return adjustPanel;
  }

  function mount({ getContext, getUser, signIn, ask, renderAnswer }) {
    const widget = document.createElement("aside");
    widget.id = "xiaoxiCompanion";
    widget.setAttribute("aria-label", "学习伴侣");
    widget.innerHTML = `
      <section id="xiaoxiPanel" class="xiaoxi-panel" role="dialog" aria-labelledby="xiaoxiTitle" hidden>
        <header class="xiaoxi-header">
          <div class="xiaoxi-drag-handle" tabindex="0" role="group" aria-label="移动学习伴侣" aria-keyshortcuts="ArrowUp ArrowDown ArrowLeft ArrowRight" title="拖动标题栏移动窗口">
            <div class="xiaoxi-avatar">${robot}</div>
            <div><h2 id="xiaoxiTitle">小析 · 学习伴侣</h2><p>陪你一步步想明白</p></div>
          </div>
          <button type="button" class="xiaoxi-close" aria-label="收起学习伴侣">×</button>
        </header>
        <div class="xiaoxi-context"><strong>学习上下文</strong><span></span></div>
        <div class="xiaoxi-main">
          <p class="xiaoxi-welcome">你好，我是小析。先告诉我你<strong>卡在哪一步</strong>，我们一起把推理走下去。</p>
          <div class="xiaoxi-quick">
            <button type="button" data-prompt="guide"><span aria-hidden="true">?</span>一步步问我，引导我推理</button>
            <button type="button" data-prompt="example"><span aria-hidden="true">◇</span>用例子解释当前概念</button>
            <button type="button" data-prompt="proof"><span aria-hidden="true">✓</span>检查我的证明过程</button>
            <button type="button" data-prompt="practice"><span aria-hidden="true">→</span>给我一道同类练习</button>
          </div>
          <div class="xiaoxi-messages" role="log" aria-label="对话记录" aria-relevant="additions"></div>
          <p class="xiaoxi-status" role="status" hidden></p>
          <button type="button" class="xiaoxi-retry" hidden>重试</button>
        </div>
        <form class="xiaoxi-form">
          <textarea rows="1" maxlength="3000" aria-label="问小析" placeholder="输入问题，或粘贴你的推导过程…" required></textarea>
          <button type="submit" aria-label="发送">↑</button>
        </form>
      </section>
      <button type="button" class="xiaoxi-launch" aria-label="小析学习伴侣" aria-controls="xiaoxiPanel" aria-expanded="false" aria-keyshortcuts="ArrowUp ArrowDown ArrowLeft ArrowRight" title="点击打开，拖动移动">
        ${robot}<span class="xiaoxi-badge">问我</span>
      </button>`;
    document.body.append(widget);

    const panel = widget.querySelector(".xiaoxi-panel");
    const launch = widget.querySelector(".xiaoxi-launch");
    const adjustPanel = enablePositioning(widget, launch, panel);
    const close = widget.querySelector(".xiaoxi-close");
    const body = widget.querySelector(".xiaoxi-main");
    const log = widget.querySelector(".xiaoxi-messages");
    const form = widget.querySelector("form");
    const input = form.querySelector("textarea");
    const send = form.querySelector("button");
    const status = widget.querySelector(".xiaoxi-status");
    const retry = widget.querySelector(".xiaoxi-retry");
    const quick = [...widget.querySelectorAll("[data-prompt]")];

    const conversations = new Map();
    const drafts = new Map();
    let context;
    let thread;
    let pinnedContext;
    let trigger;

    function scrollToEnd() {
      body.scrollTop = body.scrollHeight;
    }

    function appendMessage({ role, text }) {
      const bubble = document.createElement("div");
      bubble.className = `xiaoxi-message xiaoxi-${role}`;
      bubble.setAttribute("aria-label", role === "assistant" ? "小析" : "你");
      log.append(bubble);
      if (role === "assistant") renderAnswer(bubble, text);
      else bubble.textContent = text;
    }

    function updateControls() {
      const busy = thread.pending;
      status.textContent = busy ? "小析正在梳理思路…" : thread.error;
      status.hidden = !status.textContent;
      retry.hidden = !thread.retry;
      retry.disabled = busy;
      send.disabled = busy;
      quick.forEach((button) => {
        button.disabled = busy && button.dataset.prompt !== "proof";
      });
    }

    function refresh() {
      if (panel.hidden) return;
      const next = pinnedContext || getContext();
      const key = JSON.stringify([getUser(), next.key]);
      if (!conversations.has(key)) {
        conversations.set(key, {
          messages: [], sessionId: null, pending: false, error: "", retry: null, needsLogin: false,
        });
      }
      const nextThread = conversations.get(key);
      if (context?.key === next.key && nextThread === thread) return;
      if (context) drafts.set(context.key, input.value);
      context = next;
      thread = nextThread;
      input.value = drafts.get(context.key) || "";
      widget.querySelector(".xiaoxi-context span").textContent = context.label;
      log.replaceChildren();
      thread.messages.forEach(appendMessage);
      updateControls();
      scrollToEnd();
    }

    function open(override) {
      if (panel.hidden) trigger = document.activeElement;
      pinnedContext = override || null;
      panel.hidden = false;
      launch.setAttribute("aria-expanded", "true");
      refresh();
      adjustPanel();
      close.focus();
    }

    function dismiss() {
      panel.hidden = true;
      launch.setAttribute("aria-expanded", "false");
      (trigger?.getClientRects().length ? trigger : launch).focus();
    }

    async function submit(question, isRetry = false) {
      refresh();
      if (!question || thread.pending) return;
      if (!getUser() || (isRetry && thread.needsLogin)) {
        input.value = question;
        thread.needsLogin = false;
        signIn();
        return;
      }
      const active = thread;
      const activeContext = context;
      const repeat = isRetry || question === active.retry;
      active.pending = true;
      active.error = "";
      active.retry = null;
      if (!repeat) {
        const message = { role: "user", text: question };
        active.messages.push(message);
        appendMessage(message);
      }
      if (input.value.trim() === question) input.value = "";
      updateControls();
      scrollToEnd();

      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 75000);
      try {
        const result = await ask({
          message: makePrompt(activeContext, question),
          context: activeContext,
          sessionId: active.sessionId,
          signal: controller.signal,
        });
        if (typeof result.answer !== "string" || !result.answer.trim()) throw new Error("empty answer");
        active.sessionId = result.session_id;
        const message = { role: "assistant", text: result.answer };
        active.messages.push(message);
        if (thread === active) appendMessage(message);
      } catch (error) {
        active.needsLogin = error.status === 401;
        active.error = active.needsLogin ? "登录已过期，点击重试重新登录。"
          : controller.signal.aborted ? "小析这次等得有点久，可以重试。"
          : "小析暂时没有收到答复，可以重试。";
        active.retry = question;
      } finally {
        clearTimeout(timeout);
        active.pending = false;
        if (thread === active) {
          updateControls();
          scrollToEnd();
        }
      }
    }

    launch.addEventListener("click", () => panel.hidden ? open() : dismiss());
    close.addEventListener("click", dismiss);
    widget.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || panel.hidden) return;
      event.preventDefault();
      event.stopPropagation();
      dismiss();
    });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const question = input.value.trim();
      submit(question);
    });
    retry.addEventListener("click", () => submit(thread.retry, true));
    quick.forEach((button) => button.addEventListener("click", () => {
      const kind = button.dataset.prompt;
      if (kind === "proof") {
        input.value ||= prompts.proof;
        input.focus();
      } else {
        submit(prompts[kind]);
      }
    }));

    return {
      open,
      refresh,
      contextChanged() {
        pinnedContext = null;
        refresh();
      },
    };
  }

  window.XiaoxiCompanion = { mount };
})();
