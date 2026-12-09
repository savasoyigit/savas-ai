// "SAVAS'a gönder": a LinkedIn listing text arrives here from the bookmarklet
// (in the address fragment, never sent to a server) or from the phone's share
// menu (query string). Nothing is saved until the user presses Kaydet.
"use strict";

const KEY = "savas-send-draft";
const $ = (id) => document.getElementById(id);
const fields = ["url", "title", "company", "text"];

function fill(data) {
  for (const name of fields) {
    if (typeof data[name] === "string" && data[name].trim()) $(name).value = data[name].trim().slice(0, 20000);
  }
  count();
}

function fromFragment() {
  if (location.hash.length < 2) return null;
  try {
    const data = JSON.parse(decodeURIComponent(location.hash.slice(1)));
    return data && typeof data === "object" ? data : null;
  } catch {
    return null;
  } finally {
    history.replaceState(null, "", location.pathname);
  }
}

function fromShare() {
  const q = new URLSearchParams(location.search);
  if (!q.has("text") && !q.has("url")) return null;
  const text = q.get("text") || "";
  const link = q.get("url") || (text.match(/https:\/\/\S*linkedin\.com\/\S+/) || [""])[0];
  // The LinkedIn app shares a one-line "look at this job" message, not the listing.
  const listing = text.length > 300 ? text : "";
  history.replaceState(null, "", location.pathname);
  return { url: link, title: q.get("title") || "", text: listing };
}

function saveDraft() {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(Object.fromEntries(fields.map((f) => [f, $(f).value]))));
  } catch { /* private mode: the form still works */ }
}

function loadDraft() {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) || "null");
  } catch {
    return null;
  }
}

function count() {
  const n = $("text").value.trim().length;
  $("count").textContent = n ? `(${n.toLocaleString("tr-TR")} karakter)` : "";
}

function say(message, kind, link) {
  const status = $("status");
  status.className = kind || "";
  status.textContent = message;
  if (link) {
    const a = document.createElement("a");
    a.href = link.href;
    a.textContent = link.label;
    a.target = "_blank";
    status.append(" ", a);
  }
}

async function submit(event) {
  event.preventDefault();
  saveDraft();
  const body = Object.fromEntries(fields.map((f) => [f, $(f).value.trim()]));
  if (!/linkedin\.com\//.test(body.url + " " + body.text)) return say("LinkedIn ilan linki gerekli.", "err");
  if (body.text.length < 200) return say("İlan metni çok kısa; açıklamanın tamamını yapıştır.", "err");
  $("save").disabled = true;
  say("Kaydediliyor…");
  try {
    const answer = await fetch("/jobs/listing-text", {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: { "content-type": "application/json", "x-savas-csrf": "1" },
      body: JSON.stringify(body),
    });
    if (answer.status === 401) {
      return say("Önce giriş yapman gerekiyor; giriş yapıp bu sekmeye dönünce tekrar Kaydet'e bas.", "err",
                 { href: "/login?next=/ui/", label: "Giriş yap" });
    }
    const data = await answer.json().catch(() => ({}));
    if (!answer.ok) return say(typeof data.detail === "string" ? data.detail : `Kaydedilemedi (${answer.status}).`, "err");
    try { sessionStorage.removeItem(KEY); } catch { /* ignore */ }
    const name = [data.title, data.company].filter(Boolean).join(" · ");
    const goal = data.goal_resumed ? " Bekleyen iş arama hedefi devam ediyor." : "";
    say(`Kaydedildi: ${name}${data.created ? " (yeni ilan olarak eklendi)" : ""}.${goal}`, "ok", { href: "/ui/", label: "SAVAS'ı aç" });
  } catch {
    say("Sunucuya ulaşılamadı.", "err");
  } finally {
    $("save").disabled = false;
  }
}

function bookmarklet() {
  const origin = JSON.stringify(location.origin);
  const code = `(()=>{const d=document,q=s=>d.querySelector(s),g=s=>{const e=q(s);return e?e.innerText.trim():""},`
    + `sel=String(getSelection()).trim(),el=q("#job-details")||q(".jobs-description__content")||q(".jobs-description-content__text")`
    + `||q(".show-more-less-html__markup")||q(".description__text")||q("main"),`
    + `data={url:location.href,title:g(".job-details-jobs-unified-top-card__job-title")||g(".top-card-layout__title")||g("h1"),`
    + `company:g(".job-details-jobs-unified-top-card__company-name")||g(".topcard__org-name-link"),`
    + `text:(sel.length>200?sel:(el?el.innerText:"")).trim().slice(0,20000)};`
    + `window.open(${origin}+"/ui/send.html#"+encodeURIComponent(JSON.stringify(data)),"_blank","noopener")})()`;
  const link = $("bookmarklet");
  link.href = "javascript:" + encodeURIComponent(code);
  link.addEventListener("click", (event) => {
    event.preventDefault();
    say("Bu düğmeyi yer imleri çubuğuna sürükle; LinkedIn'de bir ilan açıkken tıkla.");
  });
}

addEventListener("DOMContentLoaded", () => {
  const data = fromFragment() || fromShare() || loadDraft();
  if (data) fill(data);
  $("text").addEventListener("input", count);
  $("form").addEventListener("submit", submit);
  bookmarklet();
  if (data && $("text").value.trim().length >= 200) say("Metni kontrol et ve Kaydet'e bas.");
});
