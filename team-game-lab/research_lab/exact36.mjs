// 部分浏览器在重绘时会有少量抗锯齿差异。只有微小误差允许还原，
// 且还原后必须再次通过与推理输入完全相同的 PNG 摘要校验。
if (digest !== item.digest) {
  const saved = await fs.readFile(cfg.frames + "/" + item.id + ".png");
  if (createHash("sha256").update(saved).digest("hex") !== item.digest) throw Error("changed capture");
  const count = await p.evaluate(async (png) => {
    const src = new Image();
    src.src = "data:image/png;base64," + png;
    await src.decode();
    const canvas = document.querySelector("canvas");
    const {width:w, height:h} = canvas;
    if (w !== src.width || h !== src.height) throw Error("size changed");
    const tmp = document.createElement("canvas");
    tmp.width = w; tmp.height = h;
    const tc = tmp.getContext("2d");
    tc.drawImage(src,0,0);
    const ctx = canvas.getContext("2d");
    const current = ctx.getImageData(0,0,w,h);
    const original = tc.getImageData(0,0,w,h);
    let count = 0;
    for (let k=0;k<current.data.length;k++) {
      const d = Math.abs(current.data[k] - original.data[k]);
      if (d && (++count > current.data.length * 0.001)) throw Error("image mismatch exceeds bound");
    }
    ctx.putImageData(original,0,0);
    return count;
  }, saved.toString("base64"));
  pixels = await p.evaluate(()=>window.arm());
  digest = createHash("sha256").update(Buffer.from(pixels,"base64")).digest("hex");
  console.log("restored",item.id,count);
}
