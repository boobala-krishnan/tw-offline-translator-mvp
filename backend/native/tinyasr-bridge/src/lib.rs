//! Thin C ABI bridge around the pinned TinyASR Rust core for LinguaTW.
//!
//! The upstream crate exports a C API for a static library, but LinguaTW needs
//! a shared library (cdylib) loaded through Python `ctypes`. This crate depends
//! on the pinned upstream commit and wraps its public Rust API with a deliberately
//! tiny, versioned C ABI:
//!
//! - `ltw_tinyasr_bridge_abi_version()` / `ltw_tinyasr_upstream_version()`
//! - `ltw_tinyasr_load_file(asr_path, vad_path, threads, err, err_len)`
//! - `ltw_tinyasr_transcribe(models, lang, beam, pcm, n, err, err_len)`
//! - `ltw_tinyasr_free_string(text)` / `ltw_tinyasr_free(models)`
//!
//! All strings are UTF-8. Errors are written to the caller's `err` buffer and
//! never abort the process. No network access occurs in this crate.

use std::ffi::{c_void, CStr, CString};
use std::os::raw::c_char;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::Path;
use std::slice;

use tinyasr::{Models, Transcription};

const BRIDGE_ABI_VERSION: u32 = 1;
const UPSTREAM_API_VERSION: u32 = 10;

struct BridgeModels {
    models: Models,
}

fn write_error(message: &str, err: *mut c_char, err_len: usize) {
    if err.is_null() || err_len == 0 {
        return;
    }
    let mut bytes = message.as_bytes();
    let max = err_len - 1;
    if bytes.len() > max {
        bytes = &bytes[..max];
        while let Err(_) = std::str::from_utf8(bytes) {
            bytes = &bytes[..bytes.len().saturating_sub(1)];
        }
    }
    unsafe {
        std::ptr::copy_nonoverlapping(bytes.as_ptr(), err as *mut u8, bytes.len());
        *err.add(bytes.len()) = 0;
    }
}

unsafe fn read_utf8<'a>(ptr: *const c_char, what: &str) -> Result<&'a str, String> {
    if ptr.is_null() {
        return Err(format!("missing {what}"));
    }
    CStr::from_ptr(ptr)
        .to_str()
        .map_err(|_| format!("{what} is not valid UTF-8"))
}

#[no_mangle]
pub extern "C" fn ltw_tinyasr_bridge_abi_version() -> u32 {
    BRIDGE_ABI_VERSION
}

#[no_mangle]
pub extern "C" fn ltw_tinyasr_upstream_version() -> u32 {
    tinyasr::version()
}

#[no_mangle]
pub unsafe extern "C" fn ltw_tinyasr_load_file(
    asr_path: *const c_char,
    vad_path: *const c_char,
    threads: u32,
    err: *mut c_char,
    err_len: usize,
) -> *mut c_void {
    let result = catch_unwind(AssertUnwindSafe(|| -> Result<*mut c_void, String> {
        if tinyasr::version() != UPSTREAM_API_VERSION {
            return Err(format!(
                "unsupported tinyasr API version {} (expected {})",
                tinyasr::version(),
                UPSTREAM_API_VERSION
            ));
        }
        let asr = read_utf8(asr_path, "recognizer path")?;
        let vad = read_utf8(vad_path, "VAD path")?;
        if asr.is_empty() {
            return Err("missing recognizer path".to_string());
        }
        if vad.is_empty() {
            return Err("missing VAD path".to_string());
        }
        let mut models = Models::load_file(Path::new(asr), Path::new(vad))
            .map_err(|reason| format!("model load failed: {reason}"))?;
        models.set_threads(threads as usize);
        Ok(Box::into_raw(Box::new(BridgeModels { models })) as *mut c_void)
    }));

    match result {
        Ok(Ok(handle)) => handle,
        Ok(Err(message)) => {
            write_error(&message, err, err_len);
            std::ptr::null_mut()
        }
        Err(_) => {
            write_error("tinyasr bridge panicked while loading", err, err_len);
            std::ptr::null_mut()
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn ltw_tinyasr_transcribe(
    models: *mut c_void,
    lang: *const c_char,
    beam: u32,
    pcm: *const f32,
    n: usize,
    err: *mut c_char,
    err_len: usize,
) -> *mut c_char {
    let result = catch_unwind(AssertUnwindSafe(|| -> Result<CString, String> {
        let models = (models as *mut BridgeModels)
            .as_ref()
            .ok_or_else(|| "models are not loaded".to_string())?;
        let lang = read_utf8(lang, "language")?;
        if pcm.is_null() && n > 0 {
            return Err("missing audio buffer".to_string());
        }
        let samples: &[f32] = if n == 0 {
            &[]
        } else {
            slice::from_raw_parts(pcm, n)
        };

        let mut transcription = Transcription::new(&models.models, lang, beam.max(1) as usize)?;
        transcription.push(samples);
        transcription.finish();

        let mut text = String::new();
        let mut has_words = false;
        for words in transcription {
            for word in words {
                if has_words && !word.join {
                    text.push(' ');
                }
                text.push_str(&word.text);
                has_words = true;
            }
        }
        let text: String = text.chars().filter(|ch| *ch != '\0').collect();
        CString::new(text).map_err(|_| "transcript contained NUL".to_string())
    }));

    match result {
        Ok(Ok(text)) => text.into_raw(),
        Ok(Err(message)) => {
            write_error(&message, err, err_len);
            std::ptr::null_mut()
        }
        Err(_) => {
            write_error("tinyasr bridge panicked during inference", err, err_len);
            std::ptr::null_mut()
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn ltw_tinyasr_free_string(text: *mut c_char) {
    if !text.is_null() {
        drop(CString::from_raw(text));
    }
}

#[no_mangle]
pub unsafe extern "C" fn ltw_tinyasr_free(models: *mut c_void) {
    if !models.is_null() {
        drop(Box::from_raw(models as *mut BridgeModels));
    }
}
