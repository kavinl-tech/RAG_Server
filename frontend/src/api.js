export async function apiRequest(path, { apiKey = "", token = "", ...options } = {}) {
  const headers = new Headers(options.headers || {});
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (apiKey) headers.set("X-API-Key", apiKey);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try {
      const data = await response.json();
      if (typeof data.detail === "string") message = data.detail;
      else if (Array.isArray(data.detail)) message = data.detail.map((item) => item.msg).join("；");
    } catch (_) {
      // Keep the HTTP status as the fallback message.
    }
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }

  const contentType = response.headers.get("content-type") || "";
  return contentType.includes("application/json") ? response.json() : response.text();
}

export function uploadRequest({ files, namespace, metadata, apiKey, token, onProgress }) {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    form.append("namespace", namespace);
    form.append("metadata_json", JSON.stringify(metadata));

    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/v1/documents/upload");
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    if (apiKey) xhr.setRequestHeader("X-API-Key", apiKey);
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) onProgress?.(Math.min(95, Math.round((event.loaded / event.total) * 95)));
    });
    xhr.addEventListener("load", () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || "{}"); } catch (_) { /* handled below */ }
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress?.(100);
        resolve(data);
      } else {
        reject(new Error(typeof data.detail === "string" ? data.detail : `${xhr.status} ${xhr.statusText}`));
      }
    });
    xhr.addEventListener("error", () => reject(new Error("网络连接中断")));
    xhr.send(form);
  });
}
