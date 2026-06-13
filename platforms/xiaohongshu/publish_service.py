"""发布业务逻辑：图文和视频发布。"""
from __future__ import annotations

from .browser import browser_manager


async def _ensure_context():
    """确保浏览器上下文已创建，返回新标签页。"""
    if not browser_manager.context:
        await browser_manager.launch()
    return await browser_manager.context.new_page()


async def publish_image_note(
    title: str,
    desc: str,
    images: list[str],
    tags: list[str] | None = None,
) -> dict:
    """发布图文笔记。"""
    page = None
    try:
        page = await _ensure_context()
        await page.goto("https://creator.xiaohongshu.com/publish/publish", wait_until="networkidle")
        await page.wait_for_timeout(5000)

        # 填标题
        result = await page.evaluate("""(t) => {
            var inputs = document.querySelectorAll('input');
            for(var i=0;i<inputs.length;i++){var inp=inputs[i];
                if(inp.offsetHeight>0&&inp.offsetWidth>0&&(inp.placeholder.indexOf('标题')>=0||inp.id.indexOf('title')>=0)){
                    inp.value=t;inp.dispatchEvent(new Event('input',{bubbles:true}));return {success:true};
                }
            }
            return {success:false,error:'未找到标题输入框'};
        }""", title)

        if not result.get("success"):
            return result

        # 填正文
        await page.wait_for_timeout(1000)
        await page.evaluate("""(d) => {
            var els = document.querySelectorAll('[contenteditable],textarea');
            for(var i=0;i<els.length;i++){var el=els[i];
                if(el.offsetHeight>0&&el.offsetWidth>0){
                    if(el.tagName==='TEXTAREA'){el.value=d;el.dispatchEvent(new Event('input',{bubbles:true}));}
                    else{el.textContent=d;el.dispatchEvent(new Event('input',{bubbles:true}));}
                    return;
                }
            }
        }""", desc)

        return {"success": True, "message": "已填写标题和正文，请在浏览器中完成图片上传和发布"}
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        if page:
            await page.close()


async def publish_video_note(
    title: str,
    desc: str,
    video_path: str,
    tags: list[str] | None = None,
) -> dict:
    """发布视频笔记。"""
    page = None
    try:
        page = await _ensure_context()
        await page.goto("https://creator.xiaohongshu.com/publish/publish?type=video", wait_until="networkidle")
        await page.wait_for_timeout(5000)

        await page.evaluate("""(t) => {
            var inputs = document.querySelectorAll('input');
            for(var i=0;i<inputs.length;i++){var inp=inputs[i];
                if(inp.offsetHeight>0&&inp.offsetWidth>0&&(inp.placeholder.indexOf('标题')>=0||inp.id.indexOf('title')>=0)){
                    inp.value=t;inp.dispatchEvent(new Event('input',{bubbles:true}));return;
                }
            }
        }""", title)

        return {"success": True, "message": "已填写标题，请在浏览器中上传视频并发布"}
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        if page:
            await page.close()
