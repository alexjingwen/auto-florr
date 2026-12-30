// Only the self-contained pages hosted by this experiment. Nothing from DOM goes to a model.
const {writeFile}=await import("node:fs/promises");
const raster=async()=>{
 if(!cfg.url.startsWith("http://127.0.0.1:")||!(await p.url()).startsWith(cfg.url+"/")) throw Error("not a local test page");
 const png=await p.evaluate(async()=>{
    await document.fonts.ready;
    const w=innerWidth,h=innerHeight;
    const clone=document.documentElement.cloneNode(true);
    clone.querySelectorAll("script").forEach(s=>s.remove());
    const canvases=document.querySelectorAll("canvas");
    clone.querySelectorAll("canvas").forEach((el,i)=>{
       const image=new Image();
       image.src=canvases[i].toDataURL("image/png");
       for(const a of el.attributes) image.setAttribute(a.name,a.value);
       el.replaceWith(image);
    });
    clone.querySelectorAll("style").forEach(s=>s.textContent=s.textContent.replace(/\bcanvas\b/g,"img"));
    const root=new XMLSerializer().serializeToString(clone);
    const svg='<svg xmlns="http://www.w3.org/2000/svg" width="'+w+'" height="'+h+'"><foreignObject width="100%" height="100%">'+root+'</foreignObject></svg>';
    const img=new Image();
    img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg);
    await img.decode();
    const canvas=document.createElement("canvas");
    canvas.width=w;canvas.height=h;
    const ctx=canvas.getContext("2d");
    ctx.fillStyle=getComputedStyle(document.body).backgroundColor;
    ctx.fillRect(0,0,w,h);
    ctx.drawImage(img,0,0);
    return canvas.toDataURL("image/png").split(",")[1];
 });
 await writeFile(cfg.frame,Buffer.from(png,"base64"));
};
