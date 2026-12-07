// Gallery: PhotoSwipe lightbox with a date/tags caption, tag editing,
// multi-select bulk actions, and album rename/delete.
import PhotoSwipeLightbox from "../vendor/photoswipe/photoswipe-lightbox.esm.min.js";
import { api, splitTags } from "./api.js";

const gallery = document.getElementById("gallery");
const script = document.getElementById("gallery-script");
const albumId = script?.dataset.albumId;
const canEdit = gallery?.dataset.canEdit === "1";

// ---------- Lightbox ----------

const tagsOf = (a) => (a.dataset.tags ? a.dataset.tags.split("|") : []);

function el(tag, attrs = {}, text = "") {
  const node = document.createElement(tag);
  Object.assign(node, attrs);
  if (text) node.textContent = text;
  return node;
}

function renderCaption(container, anchor) {
  container.replaceChildren();
  if (!anchor) return;
  const { title, date, album } = anchor.dataset;
  if (title) container.append(el("strong", {}, title + " "));
  container.append(el("span", { className: "pswp-meta" }, `${date}${albumId ? "" : " · " + album}`));

  const tagRow = el("div", { className: "pswp-tags" });
  for (const name of tagsOf(anchor)) {
    const chip = el("span", { className: "chip" }, name);
    if (canEdit) {
      const x = el("button", { type: "button", className: "chip-x", title: `Remove ${name}` }, "×");
      x.addEventListener("click", () => editTags(anchor, container, { remove: [name] }));
      chip.append(x);
    }
    tagRow.append(chip);
  }
  if (canEdit) {
    const form = el("form", { className: "pswp-add-tag" });
    const input = el("input", { type: "text", placeholder: "add tag", autocomplete: "off" });
    input.setAttribute("list", "tag-suggestions");
    // Keep PhotoSwipe's keyboard shortcuts from firing while typing.
    input.addEventListener("keydown", (e) => e.stopPropagation());
    form.append(input);
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const add = splitTags(input.value);
      if (add.length) editTags(anchor, container, { add });
    });
    tagRow.append(form);
  }
  container.append(tagRow);
}

async function editTags(anchor, container, change) {
  try {
    const res = await api(`/api/photos/${anchor.dataset.photoId}/tags/`, { body: change });
    anchor.dataset.tags = res.tags.map((t) => t.name).join("|");
    renderCaption(container, anchor);
    container.querySelector("input")?.focus();
  } catch (err) {
    alert(err.message);
  }
}

if (gallery) {
  const lightbox = new PhotoSwipeLightbox({
    gallery: "#gallery",
    children: "a[data-pswp-width]",
    pswpModule: () => import("../vendor/photoswipe/photoswipe.esm.min.js"),
    bgOpacity: 0.95,
  });
  lightbox.on("uiRegister", () => {
    lightbox.pswp.ui.registerElement({
      name: "caption",
      order: 9,
      isButton: false,
      appendTo: "root",
      onInit: (container, pswp) => {
        container.classList.add("pswp-caption");
        pswp.on("change", () => renderCaption(container, pswp.currSlide.data.element));
      },
    });
  });
  lightbox.init();
}

// ---------- Favorites ----------

function showFavorite(button, on) {
  button.classList.toggle("on", on);
  button.setAttribute("aria-pressed", String(on));
  button.title = on ? "Remove from favorites" : "Add to favorites";
}

gallery?.addEventListener("click", async (e) => {
  const button = e.target.closest(".tile .fav");
  if (!button) return;
  e.preventDefault();
  const on = !button.classList.contains("on");
  showFavorite(button, on); // update right away; undo if the server says no
  try {
    const photoId = button.closest(".tile").dataset.photoId;
    await api(`/api/photos/${photoId}/favorite/`, { body: { favorite: on } });
  } catch (err) {
    showFavorite(button, !on);
    alert(err.message);
  }
});

// ---------- Tag suggestions ----------

const datalist = document.getElementById("tag-suggestions");
if (datalist) {
  api("/api/tags/", { method: "GET" })
    .then(({ tags }) => datalist.replaceChildren(...tags.map((t) => el("option", { value: t }))))
    .catch(() => {});
}

// ---------- Selection + bulk actions ----------

// The header wraps onto more lines on narrow screens; keep the sticky select
// bar just below it whatever its height.
const topbar = document.querySelector(".topbar");
if (topbar) {
  new ResizeObserver(() =>
    document.documentElement.style.setProperty("--topbar-h", `${topbar.offsetHeight}px`)
  ).observe(topbar);
}

const selectbar = document.querySelector(".selectbar");
const selectToggle = document.querySelector(".select-toggle");
const selected = new Set();
// Select mode: checkboxes always visible and tapping a photo selects it instead
// of opening the lightbox. Needed on touchscreens, which have no hover.
let selecting = false;

function refreshSelectbar() {
  if (!selectbar) return;
  selectbar.hidden = !selecting && selected.size === 0;
  selectbar.querySelector(".sel-count").textContent = `${selected.size} selected`;
}

function setSelected(tile, on) {
  const id = tile.dataset.photoId;
  on ? selected.add(id) : selected.delete(id);
  tile.querySelector("input.select").checked = on;
  tile.classList.toggle("selected", on);
}

function clearSelection() {
  gallery.querySelectorAll(".tile.selected").forEach((t) => setSelected(t, false));
}

function setSelecting(on) {
  selecting = on;
  gallery.classList.toggle("selecting", on);
  selectToggle.setAttribute("aria-pressed", String(on));
  selectToggle.textContent = on ? "Done" : "Select";
  if (!on) clearSelection();
  refreshSelectbar();
}

selectToggle?.addEventListener("click", () => setSelecting(!selecting));

gallery?.addEventListener("change", (e) => {
  if (!e.target.matches("input.select")) return;
  setSelected(e.target.closest(".tile"), e.target.checked);
  refreshSelectbar();
});

// Capture phase runs before PhotoSwipe's click handler on the same element.
gallery?.addEventListener(
  "click",
  (e) => {
    if (!selecting) return;
    const link = e.target.closest(".tile a");
    if (!link) return;
    e.preventDefault();
    e.stopPropagation();
    const tile = link.closest(".tile");
    setSelected(tile, !tile.classList.contains("selected"));
    refreshSelectbar();
  },
  true
);

selectbar?.addEventListener("click", async (e) => {
  const action = e.target.dataset.bulk;
  if (!action) return;
  const ids = [...selected];
  const tagInput = selectbar.querySelector(".bulk-tag-input");
  if (action === "clear") {
    clearSelection();
    refreshSelectbar();
    return;
  }
  if (action === "done") return setSelecting(false);
  if (!ids.length) return;
  try {
    if (action === "tag" || action === "untag") {
      const names = splitTags(tagInput.value);
      if (!names.length) return tagInput.focus();
      await api("/api/photos/bulk-tag/", {
        body: { photo_ids: ids, [action === "tag" ? "add" : "remove"]: names },
      });
    } else if (action === "move") {
      const target = selectbar.querySelector(".bulk-move-target").value;
      if (!target) return;
      for (const id of ids) await api(`/api/photos/${id}/move/`, { body: { album_id: target } });
    } else if (action === "delete") {
      if (!confirm(`Permanently delete ${ids.length} photo(s)? This can't be undone.`)) return;
      await api("/api/photos/bulk-delete/", { body: { photo_ids: ids } });
    }
    location.reload();
  } catch (err) {
    alert(err.message);
  }
});

// ---------- Album rename / delete (owner) ----------

document.getElementById("rename-album")?.addEventListener("click", async () => {
  const name = prompt("New album name", script.dataset.albumName);
  if (!name || name === script.dataset.albumName) return;
  try {
    await api(`/api/albums/${albumId}/`, { method: "PATCH", body: { name } });
    location.reload();
  } catch (err) {
    alert(err.message);
  }
});

document.getElementById("delete-album")?.addEventListener("click", async () => {
  const typed = prompt(
    `This permanently deletes the album and ALL its photos for everyone it's shared with.\n` +
      `Type the album name to confirm:`
  );
  if (typed !== script.dataset.albumName) return;
  try {
    await api(`/api/albums/${albumId}/`, { method: "DELETE" });
    location.href = "/albums/";
  } catch (err) {
    alert(err.message);
  }
});
