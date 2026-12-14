(() => {
  const viewport = document.getElementById("courseViewport");
  const tabs = [...document.querySelectorAll(".course-topics [role=tab]")];
  const slides = [...viewport.children];
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let activeIndex = 0;
  let settleTimer;

  const applications = [
    "人工智能 · 用谓词和量词表示知识，检验推理是否成立。",
    "数据库 · 用集合运算描述查询，用关系刻画数据之间的联系。",
    "计算机网络 · 把路由器和链路建成图，求出最短路径。",
    "密码学 · 用群中的运算理解密钥交换的数学基础。",
  ];

  function setActive(index) {
    document.getElementById("courseApplication").textContent = applications[index];
    activeIndex = index;
    tabs.forEach((tab, position) => {
      const active = position === index;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
      slides[position].inert = !active;
    });
  }

  function showSlide(index) {
    setActive(index);
    viewport.scrollTo({
      left: slides[index].offsetLeft,
      behavior: reducedMotion.matches ? "instant" : "smooth",
    });
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => showSlide(index));
    tab.addEventListener("keydown", (event) => {
      const destinations = {
        ArrowLeft: (index - 1 + tabs.length) % tabs.length,
        ArrowRight: (index + 1) % tabs.length,
        Home: 0,
        End: tabs.length - 1,
      };
      if (!Object.hasOwn(destinations, event.key)) return;
      event.preventDefault();
      const destination = destinations[event.key];
      showSlide(destination);
      tabs[destination].focus({ preventScroll: true });
    });
  });

  viewport.addEventListener("scroll", () => {
    clearTimeout(settleTimer);
    settleTimer = setTimeout(() => {
      if (!viewport.clientWidth) return;
      const index = Math.round(viewport.scrollLeft / viewport.clientWidth);
      if (index >= 0 && index < tabs.length) setActive(index);
    }, 110);
  }, { passive: true });
  new ResizeObserver(() => {
    if (viewport.clientWidth) viewport.scrollLeft = slides[activeIndex].offsetLeft;
  }).observe(viewport);

  const blue = "#1262ac";
  const ink = "#0e233b";

  function circle(context, x, y, radius) {
    context.beginPath();
    context.arc(x, y, radius, 0, Math.PI * 2);
  }

  const venn = document.getElementById("courseVenn").getContext("2d");
  if (venn) {
    const left = 193;
    const right = 307;
    const y = 103;
    const radius = 93;
    venn.scale(2, 2);
    venn.lineWidth = 1.5;
    venn.strokeStyle = blue;
    circle(venn, left, y, radius);
    venn.fillStyle = "#d7e9fb";
    venn.fill();
    circle(venn, right, y, radius);
    venn.fillStyle = "#cfdef8";
    venn.fill();
    venn.save();
    circle(venn, right, y, radius);
    venn.clip();
    circle(venn, left, y, radius);
    venn.fillStyle = blue;
    venn.fill();
    venn.restore();
    for (const center of [left, right]) {
      circle(venn, center, y, radius);
      venn.stroke();
    }
    venn.textAlign = "center";
    venn.textBaseline = "middle";
    venn.font = "italic 32px Georgia";
    venn.fillStyle = ink;
    venn.fillText("A", 147, y);
    venn.fillText("B", 353, y);
    venn.fillStyle = "white";
    venn.font = "italic 23px Georgia";
    venn.fillText("A ∩ B", 250, y);
  }

  const graph = document.getElementById("courseGraphDiagram").getContext("2d");
  if (graph) {
    const vertices = {
      A: { x: 55, y: 98, labelX: -23, labelY: 3 },
      B: { x: 167, y: 58, labelX: 0, labelY: -19 },
      C: { x: 167, y: 145, labelX: 0, labelY: 23 },
      D: { x: 320, y: 98, labelX: 18, labelY: -18 },
      E: { x: 431, y: 148, labelX: 20, labelY: 2 },
    };
    const path = ["A", "B", "D"];
    graph.scale(2, 2);
    const edges = [["A", "C"], ["C", "D"], ["D", "E"], ["A", "B", true], ["B", "D", true]];
    for (const [from, to, active] of edges) {
      graph.beginPath();
      graph.moveTo(vertices[from].x, vertices[from].y);
      graph.lineTo(vertices[to].x, vertices[to].y);
      graph.lineWidth = active ? 4 : 1.5;
      graph.strokeStyle = active ? blue : "#7893b4";
      graph.stroke();
    }
    graph.font = "italic 24px Georgia";
    graph.textAlign = "center";
    graph.textBaseline = "middle";
    for (const [label, { x, y, labelX, labelY }] of Object.entries(vertices)) {
      circle(graph, x, y, 8);
      graph.fillStyle = path.includes(label) ? blue : "#7893b4";
      graph.fill();
      graph.fillStyle = ink;
      graph.fillText(label, x + labelX, y + labelY);
    }
  }
})();
