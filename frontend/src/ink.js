export function signaturePad(canvasEl, onChange = () => {}) {
  const context = canvasEl.getContext("2d"),
    owner = canvasEl.closest(".signing-dialog");
  const controller = new AbortController(),
    signal = controller.signal;
  let strokes = [],
    current = null,
    pointer = null,
    pointCount = 0;
  const stopDefault = (event) => {
    if (event.cancelable) event.preventDefault();
  };
  function repaint() {
    context.clearRect(0, 0, canvasEl.width, canvasEl.height);
    context.strokeStyle = "#182e4b";
    context.lineWidth = 3;
    context.lineCap = "round";
    context.lineJoin = "round";
    for (const stroke of strokes) {
      context.beginPath();
      stroke.forEach(([x, y], i) => {
        if (!i) context.moveTo(x * canvasEl.width, y * canvasEl.height);
        else context.lineTo(x * canvasEl.width, y * canvasEl.height);
      });
      context.stroke();
    }
  }
  function point(event) {
    const bounds = canvasEl.getBoundingClientRect();
    return [
      Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)),
      Math.max(0, Math.min(1, (event.clientY - bounds.top) / bounds.height)),
    ].map((v) => Math.round(v * 10000) / 10000);
  }
  function append(event) {
    if (!current || pointCount >= 2500) return;
    const p = point(event),
      last = current[current.length - 1];
    if (Math.hypot(p[0] - last[0], p[1] - last[1]) > 0.002) {
      current.push(p);
      pointCount++;
    }
  }
  function begin(event, id) {
    stopDefault(event);
    if (
      pointer !== null ||
      owner?.classList.contains("signature-drawing") ||
      strokes.length >= 100 ||
      pointCount >= 2500
    )
      return false;
    window.getSelection()?.removeAllRanges();
    pointer = id;
    current = [point(event)];
    strokes.push(current);
    pointCount++;
    owner?.classList.add("signature-drawing");
    onChange();
    return true;
  }
  function finish(event) {
    if (pointer === null) return;
    if (event) append(event);
    const captured = pointer;
    pointer = null;
    current = null;
    owner?.classList.remove("signature-drawing");
    // Clear state before release: lostpointercapture must not end another stroke.
    if (canvasEl.hasPointerCapture?.(captured))
      canvasEl.releasePointerCapture(captured);
    repaint();
    onChange();
  }
  if (window.PointerEvent) {
    canvasEl.addEventListener(
      "pointerdown",
      (event) => {
        if (event.button !== 0) return;
        if (begin(event, event.pointerId)) {
          // Keep a window listener as well: Safari can lose capture outside the canvas.
          try {
            canvasEl.setPointerCapture(event.pointerId);
          } catch {}
        }
      },
      { signal, passive: false },
    );
    window.addEventListener(
      "pointermove",
      (event) => {
        if (event.pointerId !== pointer || !current) return;
        stopDefault(event);
        const samples = event.getCoalescedEvents?.() || [];
        for (const sample of samples) append(sample);
        append(event);
        repaint();
        onChange();
      },
      { signal, passive: false, capture: true },
    );
    window.addEventListener(
      "pointerup",
      (event) => {
        if (event.pointerId === pointer) {
          stopDefault(event);
          finish(event);
        }
      },
      { signal, passive: false, capture: true },
    );
    window.addEventListener(
      "pointercancel",
      (event) => {
        if (event.pointerId === pointer) finish();
      },
      { signal, capture: true },
    );
    // iOS long-press and touch defaults are independent of pointer preventDefault.
    canvasEl.addEventListener("touchstart", stopDefault, {
      signal,
      passive: false,
    });
    canvasEl.addEventListener("touchmove", stopDefault, {
      signal,
      passive: false,
    });
    canvasEl.addEventListener(
      "touchend",
      (event) => {
        stopDefault(event);
        if (event.touches.length === 0) finish();
      },
      { signal, passive: false },
    );
    canvasEl.addEventListener("touchcancel", () => finish(), { signal });
  } else {
    canvasEl.addEventListener(
      "touchstart",
      (event) => {
        stopDefault(event);
        if (pointer !== null) return;
        const touch = event.changedTouches[0];
        if (touch) begin(touch, touch.identifier);
      },
      { signal, passive: false },
    );
    window.addEventListener(
      "touchmove",
      (event) => {
        if (pointer === null) return;
        const touch = Array.from(event.changedTouches).find(
          (t) => t.identifier === pointer,
        );
        if (touch) {
          stopDefault(event);
          append(touch);
          repaint();
          onChange();
        }
      },
      { signal, passive: false, capture: true },
    );
    window.addEventListener(
      "touchend",
      (event) => {
        const touch = Array.from(event.changedTouches).find(
          (t) => t.identifier === pointer,
        );
        if (touch) {
          stopDefault(event);
          finish(touch);
        }
      },
      { signal, passive: false, capture: true },
    );
    window.addEventListener("touchcancel", () => finish(), {
      signal,
      capture: true,
    });
  }
  canvasEl.addEventListener("contextmenu", stopDefault, { signal });
  canvasEl.addEventListener("selectstart", stopDefault, { signal });
  canvasEl.addEventListener("dragstart", stopDefault, { signal });
  window.addEventListener("blur", () => finish(), { signal });
  const destroy = () => {
    finish();
    controller.abort();
  };
  owner?.addEventListener("signature-dispose", destroy, { signal, once: true });
  owner?.addEventListener("close", destroy, { signal, once: true });
  return {
    clear() {
      finish();
      strokes = [];
      pointCount = 0;
      repaint();
      onChange();
    },
    restore(value) {
      if (!Array.isArray(value) || value.length > 100) return false;
      let count = 0;
      for (const stroke of value) {
        if (!Array.isArray(stroke) || !stroke.length) return false;
        count += stroke.length;
        for (const p of stroke)
          if (
            !Array.isArray(p) ||
            p.length !== 2 ||
            p.some(
              (n) =>
                typeof n !== "number" || !Number.isFinite(n) || n < 0 || n > 1,
            )
          )
            return false;
      }
      if (count > 2500) return false;
      finish();
      strokes = JSON.parse(JSON.stringify(value));
      pointCount = count;
      repaint();
      return true;
    },
    value() {
      return strokes;
    },
    valid() {
      return (
        pointCount >= 5 &&
        strokes.reduce(
          (total, s) =>
            total +
            s.reduce(
              (n, p, i) =>
                n +
                (i ? Math.hypot(p[0] - s[i - 1][0], p[1] - s[i - 1][1]) : 0),
              0,
            ),
          0,
        ) >= 0.1
      );
    },
    destroy,
  };
}
