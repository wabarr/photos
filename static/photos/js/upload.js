// Uploader: resize in the browser, then PUT straight to GCS with signed URLs.
//
// Per file:
//   preprocess  → read EXIF date, decode upright, resize to display + thumbnail,
//                 ask Django for signed PUT URLs, swap the file's data for the display JPEG
//   upload      → Uppy XHRUpload PUTs the display image to its signed URL
//   postprocess → PUT the thumbnail, then tell Django to finalize the photo
import { Uppy, Dashboard, XHRUpload } from "../vendor/uppy/uppy.min.mjs";
import { parse as parseExif } from "../vendor/exifr/lite.esm.mjs";
import createPica from "../vendor/pica/pica.min.mjs";
import { api, splitTags } from "./api.js";

const DISPLAY_MAX = 2560;
const THUMB_MAX = 400;
const OUTPUT_TYPE = "image/jpeg";
// exifr's lite build can't take a list of tag names; read just the EXIF block instead.
const EXIF_OPTIONS = { ifd0: false, exif: true, gps: false, interop: false, ifd1: false };

const albumSelect = document.getElementById("album-select");
const batchTags = document.getElementById("batch-tags");
const viewAlbum = document.getElementById("view-album");
const pica = createPica();

function updateViewLink() {
  viewAlbum.href = `/albums/${albumSelect.value}/`;
}
albumSelect.addEventListener("change", updateViewLink);
updateViewLink();

async function readTakenAt(file) {
  try {
    const exif = await parseExif(file, EXIF_OPTIONS);
    const date = exif?.DateTimeOriginal || exif?.CreateDate;
    return date instanceof Date && !isNaN(date) ? date.toISOString() : null;
  } catch {
    return null;
  }
}

async function resizeTo(bitmap, maxEdge, quality) {
  const scale = Math.min(1, maxEdge / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  await pica.resize(bitmap, canvas);
  // Re-encoding also strips EXIF (including GPS location) from what gets stored.
  const blob = await pica.toBlob(canvas, OUTPUT_TYPE, quality);
  return { blob, width: canvas.width, height: canvas.height };
}

async function prepareFile(uppy, fileId) {
  const file = uppy.getFile(fileId);
  const albumId = albumSelect.value;
  uppy.emit("preprocess-progress", file, { mode: "indeterminate", message: "Resizing…" });

  const takenAt = await readTakenAt(file.data);
  let bitmap;
  try {
    bitmap = await createImageBitmap(file.data, { imageOrientation: "from-image" });
  } catch {
    throw new Error(`${file.name}: this browser can't decode this image type`);
  }
  const display = await resizeTo(bitmap, DISPLAY_MAX, 0.85);
  const thumb = await resizeTo(bitmap, THUMB_MAX, 0.8);
  bitmap.close();

  const signed = await api(`/api/albums/${albumId}/uploads/sign/`, {
    body: {
      filename: file.name,
      content_type: OUTPUT_TYPE,
      display_bytes: display.blob.size,
      thumb_bytes: thumb.blob.size,
    },
  });

  uppy.setFileState(fileId, {
    data: display.blob,
    size: display.blob.size,
    type: OUTPUT_TYPE,
    xhrUpload: { endpoint: signed.display.url, headers: signed.display.headers },
  });
  uppy.setFileMeta(fileId, {
    photoId: signed.photo_id,
    albumId,
    takenAt,
    width: display.width,
    height: display.height,
  });
  // Blobs and URLs aren't serializable meta; keep them off to the side.
  pending.set(fileId, { thumbBlob: thumb.blob, thumbSigned: signed.thumb, tags: splitTags(batchTags.value) });
  uppy.emit("preprocess-complete", uppy.getFile(fileId));
}

async function finishFile(uppy, fileId) {
  const file = uppy.getFile(fileId);
  const extra = pending.get(fileId);
  if (!file || !extra || file.error) return;
  uppy.emit("postprocess-progress", file, { mode: "indeterminate", message: "Saving…" });

  const res = await fetch(extra.thumbSigned.url, {
    method: "PUT",
    headers: extra.thumbSigned.headers,
    body: extra.thumbBlob,
  });
  if (!res.ok) throw new Error(`${file.name}: thumbnail upload failed (${res.status})`);

  await api(`/api/photos/${file.meta.photoId}/finalize/`, {
    body: {
      width: file.meta.width,
      height: file.meta.height,
      taken_at: file.meta.takenAt,
      tags: extra.tags,
    },
  });
  pending.delete(fileId);
  uppy.emit("postprocess-complete", uppy.getFile(fileId));
}

const pending = new Map();

const uppy = new Uppy({
  restrictions: { allowedFileTypes: ["image/*"], maxFileSize: 200 * 1024 * 1024 },
  autoProceed: false,
})
  .use(Dashboard, {
    inline: true,
    target: "#uploader",
    height: 460,
    width: "100%",
    proudlyDisplayPoweredByUppy: false,
    note: "JPEG, PNG, WebP, and (in Safari) HEIC. Resized before upload.",
  })
  .use(XHRUpload, {
    method: "PUT",
    formData: false,
    endpoint: "", // replaced per file with its signed URL (file.xhrUpload)
    limit: 3,
    timeout: 120 * 1000,
    getResponseData: () => ({}), // GCS returns an empty body
  });

uppy.addPreProcessor(async (fileIds) => {
  // Sequential: decoding many large photos at once can exhaust memory.
  for (const id of fileIds) {
    try {
      await prepareFile(uppy, id);
    } catch (err) {
      uppy.info(err.message, "error", 8000);
      uppy.removeFile(id);
    }
  }
});

uppy.addPostProcessor(async (fileIds) => {
  for (const id of fileIds) {
    try {
      await finishFile(uppy, id);
    } catch (err) {
      uppy.info(err.message, "error", 8000);
    }
  }
});

// Explain storage failures instead of Uppy's generic "upload failed".
uppy.on("upload-error", (file, error, response) => {
  const status = response?.status ?? error?.request?.status ?? 0;
  const body = response?.body?.raw ?? error?.request?.responseText ?? "";
  let message;
  if (!status) {
    message =
      "Couldn't reach Google Cloud Storage. The bucket's CORS rules probably don't allow " +
      `${location.origin} (run: manage.py bucket_cors --apply).`;
  } else {
    const code = /<Code>([^<]+)<\/Code>/.exec(body)?.[1];
    message = `Storage rejected the upload (${status}${code ? " " + code : ""}).`;
  }
  console.error("Upload to GCS failed", { file: file?.name, status, body, error });
  uppy.info(message, "error", 15000);
});

uppy.on("complete", (result) => {
  if (result.successful?.length) {
    uppy.info(`${result.successful.length} photo(s) uploaded`, "success", 5000);
  }
});
