"""互动业务逻辑：点赞、评论、收藏。

使用独立标签页操作，避免与其他请求共享页面导致导航冲突。
对标 MediaCrawler：每个交互操作独立 page + 合理 wait 确保页面加载完成。
"""
from __future__ import annotations

from .browser import browser_manager


async def _ensure_context():
    """确保浏览器上下文已创建，返回新标签页。"""
    if not browser_manager.context:
        await browser_manager.launch()
    return await browser_manager.context.new_page()


async def like_note(note_id: str, xsec_token: str, liked: bool = True) -> dict:
    """点赞或取消点赞笔记。"""
    page = None
    try:
        page = await _ensure_context()
        url = f"https://www.xiaohongshu.com/explore/{note_id}?xsec_token={xsec_token}"
        await page.goto(url, wait_until="networkidle", timeout=60000)
        await page.wait_for_timeout(5000)

        result = await page.evaluate("""() => {
            var btns = document.querySelectorAll('[class*=\"like\"],[class*=\"collect\"],[class*=\"star\"]');
            for(var i=0;i<btns.length;i++){
                var b=btns[i];
                if(b.offsetHeight>0&&b.offsetWidth>0&&b.textContent.indexOf('赞')>=0){
                    b.click();return {success:true};
                }
            }
            return {success:false,error:'未找到点赞按钮'};
        }""")
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        if page:
            await page.close()


async def comment_note(note_id: str, xsec_token: str, content: str) -> dict:
    """评论笔记。"""
    page = None
    try:
        page = await _ensure_context()
        url = f"https://www.xiaohongshu.com/explore/{note_id}?xsec_token={xsec_token}"
        await page.goto(url, wait_until="networkidle")
        await page.wait_for_timeout(5000)

        result = await page.evaluate("""(content) => {
            var inputs = document.querySelectorAll('input,textarea,[contenteditable]');
            for(var i=0;i<inputs.length;i++){
                var inp=inputs[i];
                if(inp.offsetHeight>0&&inp.offsetWidth>0){
                    if(inp.tagName==='INPUT'||inp.tagName==='TEXTAREA'){
                        inp.value=content;
                        inp.dispatchEvent(new Event('input',{bubbles:true}));
                    } else {
                        inp.textContent=content;
                        inp.dispatchEvent(new Event('input',{bubbles:true}));
                    }
                    return {success:true,message:'已填写评论，请手动点击发送'};
                }
            }
            return {success:false,error:'未找到评论输入框'};
        }""", content)
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        if page:
            await page.close()


async def favorite_note(note_id: str, xsec_token: str, favorited: bool = True) -> dict:
    """收藏或取消收藏笔记。"""
    page = None
    try:
        page = await _ensure_context()
        url = f"https://www.xiaohongshu.com/explore/{note_id}?xsec_token={xsec_token}"
        await page.goto(url, wait_until="networkidle")
        await page.wait_for_timeout(3000)

        result = await page.evaluate("""() => {
            var btns = document.querySelectorAll('[class*=\"collect\"],[class*=\"favorite\"],[class*=\"star\"]');
            for(var i=0;i<btns.length;i++){
                var b=btns[i];
                if(b.offsetHeight>0&&b.offsetWidth>0&&(b.textContent.indexOf('收藏')>=0||b.textContent.indexOf('收')>=0)){
                    b.click();return {success:true};
                }
            }
            return {success:false,error:'未找到收藏按钮'};
        }""")
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        if page:
            await page.close()
