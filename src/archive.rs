//! Host-local exact evidence archive. Each instance is a separate session.
//! No filesystem paths, network, execution or cross-session lookup.
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Locator {
    pub id: String,
    pub byte_len: usize,
    pub sha256: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Match {
    pub id: String,
    pub start: usize,
    pub end: usize,
}

struct Entry {
    bytes: Vec<u8>,
    locator: Locator,
    mask_metadata_sha256: Option<[u8; 32]>,
}

pub struct Archive {
    entries: BTreeMap<String, Entry>,
    max_bytes: usize,
    used_bytes: usize,
}

impl Archive {
    pub fn new(max_bytes: usize) -> Self {
        Self {
            entries: BTreeMap::new(),
            max_bytes,
            used_bytes: 0,
        }
    }

    /// An existing ID can be inserted again only with byte-identical content.
    pub fn capture(&mut self, id: &str, bytes: &[u8]) -> Result<Locator, &'static str> {
        if id.is_empty()
            || id.len() > 64
            || !id
                .bytes()
                .all(|x| x.is_ascii_alphanumeric() || matches!(x, b'-' | b'_'))
        {
            return Err("invalid_id");
        }
        if let Some(old) = self.entries.get(id) {
            return if old.bytes == bytes {
                Ok(old.locator.clone())
            } else {
                Err("immutable_id")
            };
        }
        if self.entries.len() >= 16_384 {
            return Err("record_limit");
        }
        let total = self
            .used_bytes
            .checked_add(bytes.len())
            .ok_or("capacity_exceeded")?;
        if total > self.max_bytes {
            return Err("capacity_exceeded");
        }
        let locator = Locator {
            id: id.to_owned(),
            byte_len: bytes.len(),
            sha256: format!("{:x}", Sha256::digest(bytes)),
        };
        self.entries.insert(
            id.to_owned(),
            Entry {
                bytes: bytes.to_vec(),
                locator: locator.clone(),
                mask_metadata_sha256: None,
            },
        );
        self.used_bytes = total;
        Ok(locator)
    }

    /// Bind the unchanged raw evidence to its original normalized record metadata.
    /// This commitment lives in the session archive, not the editable request or receipt.
    pub(crate) fn capture_mask(
        &mut self,
        id: &str,
        bytes: &[u8],
        metadata_sha256: [u8; 32],
    ) -> Result<Locator, &'static str> {
        let locator = self.capture(id, bytes)?;
        let entry = self.entries.get_mut(id).ok_or("missing_id")?;
        match entry.mask_metadata_sha256 {
            Some(previous) if previous != metadata_sha256 => Err("immutable_mask_metadata"),
            _ => {
                entry.mask_metadata_sha256 = Some(metadata_sha256);
                Ok(locator)
            }
        }
    }

    pub(crate) fn verify_mask_metadata(
        &self,
        locator: &Locator,
        metadata_sha256: [u8; 32],
    ) -> Result<(), &'static str> {
        let entry = self.entries.get(&locator.id).ok_or("missing_id")?;
        if entry.locator != *locator {
            return Err("locator_mismatch");
        }
        if entry.mask_metadata_sha256 != Some(metadata_sha256) {
            return Err("invalid_mask_metadata");
        }
        Ok(())
    }

    /// Require the trusted locator, including length and digest. Ranges are byte based.
    pub fn recall(
        &self,
        locator: &Locator,
        start: usize,
        end: usize,
    ) -> Result<&[u8], &'static str> {
        let entry = self.entries.get(&locator.id).ok_or("missing_id")?;
        if entry.locator != *locator {
            return Err("locator_mismatch");
        }
        entry.bytes.get(start..end).ok_or("invalid_range")
    }

    /// Exact literal byte search. Return locators only, never unrequested raw data.
    /// Each query has bounded results; hosts can use precise per-record recall.
    pub fn search(&self, needle: &[u8], limit: usize) -> Vec<Match> {
        if needle.is_empty() || needle.len() > 1024 || limit == 0 {
            return vec![];
        }
        let limit = limit.min(100);
        let mut found = Vec::new();
        for (id, e) in &self.entries {
            if e.bytes.len() < needle.len() {
                continue;
            }
            for (start, w) in e.bytes.windows(needle.len()).enumerate() {
                if w == needle {
                    found.push(Match {
                        id: id.clone(),
                        start,
                        end: start + needle.len(),
                    });
                    if found.len() >= limit {
                        return found;
                    }
                }
            }
        }
        found
    }

    pub fn locator(&self, id: &str) -> Option<Locator> {
        self.entries.get(id).map(|e| e.locator.clone())
    }
    pub fn used_bytes(&self) -> usize {
        self.used_bytes
    }
}
