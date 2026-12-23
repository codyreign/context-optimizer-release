use context_optimizer::archive::Archive;
#[test]
fn binary_unicode_crlf_roundtrip_and_ranges() {
    let mut a = Archive::new(1000);
    let bytes = b"line\r\n\x00\xff UTF-8 \xe2\x9c\x93";
    let loc = a.capture("obs_1", bytes).unwrap();
    assert_eq!(a.recall(&loc, 0, bytes.len()).unwrap(), bytes);
    let hit = a.search(b"\xff", 10);
    assert_eq!(hit.len(), 1);
    assert_eq!(a.recall(&loc, hit[0].start, hit[0].end).unwrap(), b"\xff");
    assert!(a.recall(&loc, 0, 1001).is_err());
    assert!(a.recall(&loc, 5, 2).is_err());
}
#[test]
fn immutable_and_capacity_and_isolation() {
    let mut a = Archive::new(4);
    let b = Archive::new(100);
    let loc = a.capture("x", b"1234").unwrap();
    assert_eq!(a.capture("x", b"1234").unwrap(), loc);
    assert_eq!(a.capture("x", b"other").unwrap_err(), "immutable_id");
    assert_eq!(a.capture("y", b"1").unwrap_err(), "capacity_exceeded");
    assert_eq!(a.capture("../outside", b"1").unwrap_err(), "invalid_id");
    assert_eq!(b.recall(&loc, 0, 4).unwrap_err(), "missing_id");
    assert_eq!(a.used_bytes(), 4);
}
#[test]
fn tampered_locator_and_bounded_search() {
    let mut a = Archive::new(100);
    let mut loc = a.capture("x", b"aaaaaaaaaa").unwrap();
    loc.sha256 = "wrong".into();
    assert_eq!(a.recall(&loc, 0, 1).unwrap_err(), "locator_mismatch");
    assert_eq!(a.search(b"aa", 3).len(), 3);
    assert!(a.search(b"", 10).is_empty());
}
