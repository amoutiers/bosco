use navrouteedge_tides_schema::{create_schema, validate_schema};
use rusqlite::{Connection, Error};
use std::path::Path;

fn reject(result: rusqlite::Result<()>, expected: &str) {
    match result {
        Err(Error::InvalidParameterName(message)) => assert_eq!(message, expected),
        other => panic!("expected {expected}, got {other:?}"),
    }
}

fn main() {
    let mut readings = String::new();
    let mut names: Vec<_> = std::fs::read_dir("seven/data/models/v1")
        .unwrap()
        .map(|f| f.unwrap().file_name().into_string().unwrap())
        .collect();
    names.sort();
    assert_eq!(
        names,
        [
            "audit_sidecar.yml",
            "document.yml",
            "filiation.yml",
            "filiation_audit.yml",
            "hypothesis.yml",
            "individual.yml",
            "union.yml"
        ]
    );
    println!("yaml/seven/publisher/write/declarations");
    for profile in ["four", "six", "seven", "five", "mixed"] {
        let result = genealogy::models::load(&Path::new(profile).canonicalize().unwrap());
        readings.push_str(&format!(
            "yaml/{profile}/loader/read/validate {}\n",
            result.is_ok()
        ));
        match profile {
            "five" => assert_eq!(result.unwrap_err().rule, "model.fileset"),
            "mixed" => {
                let error = result.unwrap_err();
                assert_eq!(error.rule, "model.invalid_property");
                assert!(error.path.ends_with("union.yml"));
            }
            _ => {
                result.unwrap();
            }
        }
        println!("yaml/{profile}/loader/read/validate");
    }
    for version in 1..=4 {
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch(&std::fs::read_to_string(format!("v{}.sql", version.min(3))).unwrap())
            .unwrap();
        db.pragma_update(None, "user_version", version).unwrap();
        let result = validate_schema(&db);
        readings.push_str(&format!(
            "sqlite/v{version}/validator/read/validate {}\n",
            result.is_ok()
        ));
        if version == 4 {
            reject(result, "unsupported tides schema version");
        } else {
            result.unwrap();
        }
        println!("sqlite/v{version}/validator/read/validate");
        if version < 3 {
            reject(
                create_schema(&db),
                "cannot upgrade an installed tides database in place",
            );
            assert_eq!(
                db.query_row("PRAGMA user_version", [], |r| r.get::<_, i32>(0))
                    .unwrap(),
                version
            );
            println!("sqlite/v{version}/creator/write/refuse_upgrade");
        }
    }
    for malformed in [false, true] {
        let db = Connection::open_in_memory().unwrap();
        if malformed {
            db.execute_batch("CREATE TABLE constituents(id INTEGER PRIMARY KEY)")
                .unwrap();
        }
        create_schema(&db).unwrap();
        if malformed {
            reject(validate_schema(&db), "tides table does not match schema");
            println!("sqlite/v3/creator/write/reject_malformed_on_readback");
        } else {
            validate_schema(&db).unwrap();
            println!("sqlite/v3/creator/write/readback");
        }
    }
    std::fs::write("readings", readings).unwrap();
}
