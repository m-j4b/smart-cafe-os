// The anonymous loyalty card: /card/<id>. Opening it also puts the card on this phone for the next order.
{
  const $ = (id) => document.getElementById(id);
  const cardId = decodeURIComponent(location.pathname.split("/").pop());

  function toast(msg) {
    const t = $("toast"); t.textContent = msg; t.className = "toast show";
    clearTimeout(toast.h); toast.h = setTimeout(() => (t.className = "toast"), 3500);
  }
  async function load() {
    try {
      const c = await Api.cardInfo(cardId);
      $("points").textContent = c.points;
      $("code").textContent = c.code;
      $("note").textContent = c.can_redeem ? `مكافأتك جاهزة: ${c.reward_ar} 🎉 اطلبها من صفحة طاولتك.`
        : `باقيلك ${c.reward_at - c.points} نقطة على ${c.reward_ar}`;
      $("qr").src = `/api/loyalty/cards/${encodeURIComponent(cardId)}/qr.svg`;
      $("card").hidden = false;
      try { localStorage.setItem("smartcafe_card", cardId); } catch { /* private mode */ }
    } catch (e) {
      if (e.status === 404) { $("card").hidden = true; $("missing").hidden = false; }
    }
  }
  $("save").addEventListener("click", async () => {
    try {
      if (navigator.share) await navigator.share({ title: "بطاقة الولاء", url: location.href });
      else { await navigator.clipboard.writeText(location.href); toast("انتسخ الرابط ✓"); }
    } catch (e) { if (e.name !== "AbortError") toast("احفظ الصفحة من قائمة المتصفح."); }
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
  load();
}
