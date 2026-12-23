"""Exercise rollback A then refusal B in a disposable copy of the Rust tests."""
from pathlib import Path
import subprocess
import sys
import tempfile

extra = r'''
    let bad = fixture.join("other.json");
    fs::write(&bad, b"{}").unwrap();
    let mut second = args.clone();
    second[5] = bad.to_str().unwrap();
    assert!(invoke(&second).unwrap_err().contains("approved manifest SHA-256 mismatch"));
    assert!(!crop.exists());
    assert!(!root.join(".personal-record-crops-apply.json").exists());
    assert_eq!(fs::read(&record).unwrap(), before);
    assert_eq!(fs::read(&original).unwrap(), bytes);
'''

if sys.platform != "darwin":
    sys.exit("Untested: the crop fixture requires macOS and sips")
repo = Path(sys.argv[1]).resolve()
rev = "f1b37281cede837e9292bc15b1250a1d859bee78"
with tempfile.TemporaryDirectory() as tmp:
    archive = subprocess.check_output(["git", "archive", rev, "cli", "test/fixtures/english_yaml_v1"], cwd=repo)
    subprocess.run(["tar", "-xf", "-"], cwd=tmp, input=archive, check=True)
    path = Path(tmp)/"cli/src/cli/commands/crops_tests.rs"
    source = path.read_text()
    case = source[source.index('#[test]\n#[cfg(target_os'):]
    case = case.replace("approved_crop_can_resume_after_the_first_publication", "rollback_a_before_refusing_b")
    case = case.replace("    args.push(", "    let before = fs::read(&record).unwrap();\n    args.push(")
    path.write_text(source + "\n" + case.replace("    args.pop();", "    args.pop();\n" + extra))
    result = subprocess.run(["cargo", "test", "--offline", "--locked", "crops_tests::"],
                            cwd=Path(tmp)/"cli", check=True, stdout=subprocess.PIPE, text=True)
    print(result.stdout)
    if "rollback_a_before_refusing_b ... ok" not in result.stdout:
        sys.exit("Missing recovery test")
