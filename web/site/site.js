/* Landing: timing track + the two-question twin exam. No dependencies. */
(function () {
  var D = JSON.parse(document.getElementById("exam-data").textContent);

  // timing track fills as the page scrolls
  var track = document.querySelector(".track"), marks = [];
  var N = Math.max(12, Math.round(innerHeight / 22));
  for (var i = 0; i < N; i++) { var m = document.createElement("i"); track.appendChild(m); marks.push(m); }
  function fill() {
    var h = document.documentElement, p = h.scrollTop / Math.max(1, h.scrollHeight - innerHeight);
    var n = Math.round(p * N) + 1;
    marks.forEach(function (m, i) { m.classList.toggle("on", i < n); });
    document.body.classList.toggle("on-ink-top", h.scrollTop < innerHeight * .8);
  }
  addEventListener("scroll", fill, { passive: true }); fill();

  // the exam
  var exam = document.getElementById("exam"), picks = [null, null];
  var L = "ABCDEF";
  var tick = '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M3 11l5 5L17 4"/></svg>';
  var cross = '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><path d="M4 4l12 12M16 4L4 16"/></svg>';

  function build() {
    picks = [null, null]; exam.classList.remove("done");
    D.items.forEach(function (it, k) {
      var ul = exam.querySelector('[data-opts="' + k + '"]'); ul.innerHTML = "";
      ul.setAttribute("role", "radiogroup");
      it.choices.forEach(function (c, j) {
        var li = document.createElement("li"), b = document.createElement("button");
        b.type = "button"; b.className = "opt"; b.setAttribute("role", "radio"); b.setAttribute("aria-checked", "false");
        b.innerHTML = '<span class="l">' + L[j] + '</span><span class="bub"></span><span>' + c.replace(/&/g, "&amp;").replace(/</g, "&lt;") + "</span>";
        b.addEventListener("click", function () { choose(k, c, ul, b); });
        li.appendChild(b); ul.appendChild(li);
      });
      var g = exam.querySelector('[data-grade="' + k + '"]'); g.className = "grade"; g.innerHTML = "";
      exam.querySelector('[data-item="' + k + '"]').classList.remove("done");
    });
  }

  function choose(k, c, ul, btn) {
    if (exam.classList.contains("done")) return;
    picks[k] = c;
    ul.querySelectorAll(".opt").forEach(function (o) { o.setAttribute("aria-checked", o === btn ? "true" : "false"); });
    if (picks[0] !== null && picks[1] !== null) grade();
  }

  function grade() {
    var right = 0;
    D.items.forEach(function (it, k) {
      var ok = picks[k] === it.answer; if (ok) right++;
      var item = exam.querySelector('[data-item="' + k + '"]'); item.classList.add("done");
      var g = exam.querySelector('[data-grade="' + k + '"]');
      g.className = "grade " + (ok ? "ok" : "no"); g.innerHTML = (ok ? tick + "Correct" : cross + "Wrong");
      item.querySelectorAll(".opt").forEach(function (o, j) { o.classList.toggle("key", it.choices[j] === it.answer); o.disabled = false; });
    });
    var s = D.stats, pct = function (x) { return (x * 100).toFixed(1).replace(".0", "") + "%"; };
    var sc = exam.querySelector(".score"), t1 = exam.querySelector(".v1"), t2 = exam.querySelector(".v2");
    sc.innerHTML = (right === 2 ? "1" : "0") + "<span>/1 pair</span>";
    if (right === 2) {
      t1.textContent = "Both right. That is the only way a pair scores.";
      t2.textContent = "Chance earns " + pct(s.random.twin) + ". " + s.weak.name + " earns " + pct(s.weak.twin) + ". " + s.best.name + " earns " + pct(s.best.twin) + ".";
    } else if (right === 1) {
      t1.textContent = "One right is worth nothing. The two diagrams differ by a single arrow, so the answers differ.";
      t2.textContent = "A model that mostly ignores the picture still lands one of the two. " + s.weak.name + " gives the same answer to both diagrams on " + pct(s.weak.flip) + " of pairs where the truth flipped.";
    } else {
      t1.textContent = "Neither right. The answer comes from following the arrows, not from the labels.";
      t2.textContent = "Chance earns " + pct(s.random.twin) + " on pairs. " + s.best.name + " earns " + pct(s.best.twin) + ".";
    }
    exam.classList.add("done");
  }

  exam.querySelector("[data-reset]").addEventListener("click", function () { build(); exam.scrollIntoView({ block: "center", behavior: "smooth" }); });
  build();
})();
