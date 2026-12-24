//! A row of a GTA VI archive as a path safe to write under a folder, and how deep a walk follows nested archives.

/// A destination-relative path for the row `name` names, `name64` its hash, so a game path cannot escape
/// the destination: back-slashes become slashes, and empty, `.` and `..` components are dropped.
pub fn safe_out_name(name: &str, name64: u64) -> String {
    let name = name.replace('\\', "/");
    let mut parts: Vec<&str> = name
        .split('/')
        .filter(|c| !c.is_empty() && *c != "." && *c != "..")
        .collect();
    // A name64-only fallback (`hash_…`) already has no separators; a wholly-stripped name (e.g. "..")
    // falls back to the hash so a file is still written.
    if parts.is_empty() {
        return format!("hash_{name64:016x}");
    }
    // Strip a Windows drive prefix such as "C:" that a stray name could carry.
    if let Some(first) = parts.first_mut() {
        if let Some((_, rest)) = first.split_once(':') {
            *first = rest;
        }
    }
    parts.retain(|c| !c.is_empty());
    if parts.is_empty() {
        return format!("hash_{name64:016x}");
    }
    // Map the characters Windows forbids in a path component to '_' in every component, so a ':' in a
    // later component cannot open an NTFS alternate data stream and a '?'/'*' cannot glob.
    parts
        .iter()
        .map(|c| sanitize_component(c))
        .collect::<Vec<_>>()
        .join("/")
}

/// A path component with the characters Windows forbids mapped to '_'; entry names are untrusted.
pub fn sanitize_component(component: &str) -> String {
    component
        .chars()
        .map(|c| {
            if matches!(c, ':' | '*' | '?' | '"' | '<' | '>' | '|') {
                '_'
            } else {
                c
            }
        })
        .collect()
}

/// A self-referential or cyclic mount would recurse forever; real nesting is shallow, so a depth past
/// this is counted as a refusal rather than followed.
pub const MAX_DEPTH: usize = 8;
