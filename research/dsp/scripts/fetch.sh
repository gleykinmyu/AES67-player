#!/bin/bash
set -eu
mkdir -p work
while read -r sha repo || [ -n "$sha" ];do
 dir=work/${repo##*/}
 if [ ! -d "$dir/.git" ];then
   git init -q "$dir"
   git -C "$dir" fetch --depth=1 "https://github.com/$repo.git" "$sha"
   git -C "$dir" checkout --detach -q FETCH_HEAD
 fi
 test "$(git -C "$dir" rev-parse HEAD)" = "$sha"
 git -C "$dir" diff --quiet HEAD --
done <deps.lock
