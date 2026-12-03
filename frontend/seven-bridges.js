(() => {
  const canvas = document.getElementById("bridgeMap");
  const context = canvas?.getContext("2d");
  if (!context) return;

  const verdict = document.getElementById("bridgeVerdict");
  const explanation = document.getElementById("bridgeExplanation");
  const removeButton = document.getElementById("bridgeRemove");
  const replayButton = document.getElementById("bridgeReplay");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const nodes = {
    A: { x: 119, y: 111 },
    B: { x: 173, y: 34 },
    C: { x: 166, y: 186 },
    D: { x: 332, y: 116 },
  };
  const bridges = [
    { id: "AB1", from: "A", to: "B", bend: { x: 83, y: 44 } },
    { id: "AB2", from: "A", to: "B", bend: { x: 175, y: 86 } },
    { id: "AC1", from: "A", to: "C", bend: { x: 80, y: 180 } },
    { id: "AC2", from: "A", to: "C", bend: { x: 173, y: 137 } },
    { id: "AD", from: "A", to: "D", bend: { x: 223, y: 112 } },
    { id: "BD", from: "B", to: "D", bend: { x: 295, y: 33 } },
    { id: "CD", from: "C", to: "D", bend: { x: 305, y: 195 } },
  ];
  const route = [
    { id: "AB1", from: "B" },
    { id: "AC1", from: "A" },
    { id: "CD", from: "C" },
    { id: "BD", from: "D" },
    { id: "AB2", from: "B" },
    { id: "AC2", from: "A" },
  ];
  const removedBridge = "AD";
  const land = new Path2D(
    "M0 0H420V40C350 54 322 14 258 33S184 70 113 45 57 35 0 51Z " +
    "M0 185C70 147 104 184 163 166S237 170 294 193 363 165 420 181V220H0Z " +
    "M62 102C72 76 101 75 134 79S186 100 176 122 119 146 87 142 56 124 62 102Z " +
    "M282 106C293 81 325 76 358 79S395 99 391 121 375 150 339 152 278 138 282 106Z",
  );
  let frameId = 0;

  context.scale(2, 2);

  function drawMap() {
    context.fillStyle = "#dbece9";
    context.fillRect(0, 0, 420, 220);
    context.strokeStyle = "#c4ddd8";
    context.lineWidth = 1;
    for (let y = 12; y < 220; y += 15) {
      context.beginPath();
      context.moveTo(0, y);
      context.bezierCurveTo(140, y - 17, 280, y + 19, 420, y);
      context.stroke();
    }
    context.fillStyle = "#f6f4df";
    context.fill(land);
    context.strokeStyle = "#a8c9b8";
    context.stroke(land);
  }

  function drawBridge(bridge, progress, color, width, reverse = false) {
    const start = nodes[reverse ? bridge.to : bridge.from];
    const end = nodes[reverse ? bridge.from : bridge.to];
    const { bend } = bridge;
    const controlX = start.x + (bend.x - start.x) * progress;
    const controlY = start.y + (bend.y - start.y) * progress;
    const x = controlX * (1 - progress) + (bend.x + (end.x - bend.x) * progress) * progress;
    const y = controlY * (1 - progress) + (bend.y + (end.y - bend.y) * progress) * progress;
    context.beginPath();
    context.moveTo(start.x, start.y);
    context.quadraticCurveTo(controlX, controlY, x, y);
    context.strokeStyle = color;
    context.lineWidth = width;
    context.lineCap = "round";
    context.stroke();
    return { x, y };
  }

  function drawNode(label, point, degree) {
    const odd = degree % 2 === 1;
    context.beginPath();
    context.arc(point.x, point.y, 15, 0, Math.PI * 2);
    context.fillStyle = odd ? "#f7d58d" : "#173640";
    context.fill();
    context.lineWidth = 2;
    context.strokeStyle = odd ? "#97601c" : "#ffffff";
    context.stroke();
    context.textAlign = "center";
    context.textBaseline = "middle";
    context.fillStyle = odd ? "#472c12" : "#ffffff";
    context.font = "700 14px system-ui";
    context.fillText(label, point.x, point.y + 1);
    if (degree === undefined) return;
    context.beginPath();
    context.arc(point.x + 16, point.y - 12, 8, 0, Math.PI * 2);
    context.fillStyle = "#ffffff";
    context.fill();
    context.strokeStyle = odd ? "#97601c" : "#347e6a";
    context.lineWidth = 1;
    context.stroke();
    context.fillStyle = "#173640";
    context.font = "700 11px system-ui";
    context.fillText(String(degree), point.x + 16, point.y - 11);
  }

  function draw({ removed = false, edgesShown = bridges.length, nodesMarked = 4, steps = 0 } = {}) {
    drawMap();
    const degrees = { A: 0, B: 0, C: 0, D: 0 };
    bridges.forEach((bridge, index) => {
      if (removed && bridge.id === removedBridge) {
        context.setLineDash([3, 6]);
        drawBridge(bridge, 1, "#9a7764", 2);
        context.setLineDash([]);
        return;
      }
      degrees[bridge.from] += 1;
      degrees[bridge.to] += 1;
      const progress = Math.min(1, edgesShown - index);
      if (progress <= 0) return;
      drawBridge(bridge, progress, "#ffffff", 7);
      drawBridge(bridge, progress, "#387361", 3);
    });
    route.forEach((step, index) => {
      const progress = Math.min(1, steps - index);
      if (progress <= 0) return;
      const bridge = bridges.find(({ id }) => id === step.id);
      const point = drawBridge(bridge, progress, "#087e69", 6, step.from !== bridge.from);
      if (progress < 1) {
        context.beginPath();
        context.arc(point.x, point.y, 5, 0, Math.PI * 2);
        context.fillStyle = "#ffffff";
        context.fill();
      }
    });
    Object.entries(nodes).forEach(([label, point], index) => {
      drawNode(label, point, index < nodesMarked ? degrees[label] : undefined);
    });
  }

  function animate(duration, render, finish) {
    cancelAnimationFrame(frameId);
    if (reducedMotion.matches) {
      render(1);
      finish();
      return;
    }
    const start = performance.now();
    function tick(now) {
      const progress = Math.min(1, (now - start) / duration);
      render(progress);
      if (progress < 1) frameId = requestAnimationFrame(tick);
      else finish();
    }
    frameId = requestAnimationFrame(tick);
  }

  function replay() {
    removeButton.disabled = false;
    verdict.textContent = "从地图到图论";
    explanation.textContent = "把陆地看作节点，把桥看作连接节点的边。";
    draw({ edgesShown: 0, nodesMarked: 0 });
    animate(2300, (progress) => draw({
      edgesShown: Math.min(bridges.length, progress * 11),
      nodesMarked: Math.min(4, Math.max(0, Math.floor((progress - 0.65) * 12))),
    }), () => {
      verdict.textContent = "七座桥走不完";
      explanation.textContent = "四个节点的度数都是奇数。要一笔走完，奇度节点只能有 0 个或 2 个。";
    });
  }

  function removeBridge() {
    removeButton.disabled = true;
    verdict.textContent = "移除 A–D，中间这座桥";
    explanation.textContent = "只剩 B 和 C 是奇度节点，试着从 B 出发。";
    draw({ removed: true });
    animate(2550, (progress) => draw({ removed: true, steps: progress * route.length }), () => {
      verdict.textContent = "六座桥恰好各走一次";
      explanation.textContent = "只剩 B、C 两个奇度节点。路线：B → A → C → D → B → A → C。";
    });
  }

  replayButton.addEventListener("click", replay);
  removeButton.addEventListener("click", removeBridge);
  const dialog = document.getElementById("bridgeChallenge");
  document.getElementById("openBridgeChallenge").addEventListener("click", () => {
    dialog.showModal();
    replay();
  });
  dialog.addEventListener("close", () => cancelAnimationFrame(frameId));
})();
