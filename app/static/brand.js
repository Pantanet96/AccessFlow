/* Settings > Appearance: turns the picked picture into the two PNGs the server
 * stores (app/branding.py) and shows them before saving. */
(function () {
  var pick = document.getElementById("brandPick");
  if (!pick) return;
  var form = pick.form, view = document.getElementById("brandView"), bad = document.getElementById("brandBad");
  var original = view.innerHTML, last = 0, SIDE = 512;

  function draw(img, share, background) {
    var c = document.createElement("canvas"), g = c.getContext("2d");
    c.width = c.height = SIDE;
    if (background) { g.fillStyle = background; g.fillRect(0, 0, SIDE, SIDE); }
    var k = SIDE * share / Math.max(img.naturalWidth, img.naturalHeight);
    var w = img.naturalWidth * k, h = img.naturalHeight * k;
    g.imageSmoothingQuality = "high";
    g.drawImage(img, (SIDE - w) / 2, (SIDE - h) / 2, w, h);
    return c;
  }

  function attach(name, blob) {
    var files = new DataTransfer();
    if (blob) files.items.add(new File([blob], name + ".png", { type: "image/png" }));
    form.elements[name].files = files.files;
  }

  function png(canvas) { return new Promise(function (done) { canvas.toBlob(done, "image/png"); }); }

  function clear(failed) {
    attach("logo", null); attach("icon", null);
    view.innerHTML = original;
    bad.hidden = !failed;
    if (failed) pick.value = "";
  }

  pick.addEventListener("change", function () {
    var file = pick.files[0], turn = ++last;
    clear(false);
    if (!file) return;
    if (["image/png", "image/jpeg", "image/webp"].indexOf(file.type) < 0) return clear(true);
    var reader = new FileReader(), img = new Image();
    reader.onerror = img.onerror = function () { if (turn === last) clear(true); };
    reader.onload = function () { if (turn === last) img.src = reader.result; };
    img.onload = function () {
      if (turn !== last) return;
      var logo = draw(img, 1), icon = draw(img, 0.7, view.dataset.background);
      Promise.all([png(logo), png(icon)]).then(function (blobs) {
        if (turn !== last) return;
        if (!blobs[0] || !blobs[1]) return clear(true);
        attach("logo", blobs[0]); attach("icon", blobs[1]);
        view.innerHTML = "";
        [logo, icon].forEach(function (c) {
          var i = document.createElement("img");
          i.src = c.toDataURL(); i.alt = "";
          view.appendChild(i);
        });
      });
    };
    reader.readAsDataURL(file);
  });
})();
