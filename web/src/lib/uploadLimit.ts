/** The server's upload limit (75 MiB), for both upload routes. A bigger file is refused in the browser before anything is sent. */
export const MAX_UPLOAD_BYTES = 75 * 1024 * 1024;

/**
 * An upload that gets no answer for this long fails as a lost connection (big files, slow links). The server answers
 * only after the whole body and its checks of the file, which can take a minute or more.
 */
export const UPLOAD_TIMEOUT_MS = 120_000;
