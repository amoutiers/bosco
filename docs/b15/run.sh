#!/bin/sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
g=$(cd "$1" && pwd)
n=$(cd "$2" && pwd)
test "$(git -C "$g" rev-parse HEAD)" = f1b37281cede837e9292bc15b1250a1d859bee78
test "$(git -C "$n" rev-parse HEAD)" = ce22c73ed83e96f7b607164882345c80a75f9317
git -C "$g" diff --quiet HEAD -- cli
git -C "$n" diff --quiet HEAD -- libs/navrouteedge-tides-schema Cargo.toml
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
mkdir src
cp "$here/probe.rs" src/main.rs
cat >Cargo.toml <<TOML
[package]
name="b15"
version="0.1.0"
edition="2024"
[dependencies]
genealogy={path="$g/cli"}
navrouteedge-tides-schema={path="$n/libs/navrouteedge-tides-schema"}
rusqlite={version="0.44",features=["bundled"]}
TOML
for profile in four six seven five mixed; do
    dest=$profile/data/models/v1
    mkdir -p "$dest"
    rev=HEAD
    path=data/models/v1
    case "$profile" in
        four|five) path=test/fixtures/english_yaml_v1/data/models/v1 ;;
        six) rev=262d120b ;;
    esac
    for file in $(git -C "$g" ls-tree --name-only "$rev:$path"); do
        git -C "$g" show "$rev:$path/$file" > "$dest/$file"
    done
done
cp seven/data/models/v1/filiation.yml five/data/models/v1/
cp four/data/models/v1/union.yml mixed/data/models/v1/
ddl=libs/navrouteedge-tides-schema/src/schema.sql
git -C "$n" show "32d5132dd:$ddl" >v1.sql
git -C "$n" show "fd1d9fc60:$ddl" >v2.sql
git -C "$n" show "HEAD:$ddl" >v3.sql
cargo run --offline --quiet >results
cat results
cue export "$here/profiles.cue" >profiles.json
PYTHONPATH="$here/../../scripts" python3 -B "$here/compare.py"
PYTHONPATH="$here/../../scripts" python3 -B "$here/stages.py"
python3 -B "$here/bis/trial.py"
PYTHONPATH="$here/../../scripts" python3 -B "$here/native.py"
