import {test} from "node:test";
import assert from "node:assert/strict";
import {parseDiff,renderDiff} from "../reviewlab/static/diff-view.js";

test("files with spaces, rename, deletion, binary, Unicode and hunk markers stay separate",()=>{
const diff=`diff --git a/src/a b.txt b/src/a b.txt
index 123..456 100644
--- a/src/a b.txt\t
+++ b/src/a b.txt\t
@@ -2,2 +2,2 @@
--- literal marker
+++ literal marker
 context
 diff --git a/not-a-file b/not-a-file
diff --git a/old.txt b/nested/new.txt
similarity index 100%
rename from old.txt
rename to nested/new.txt
diff --git a/gone.txt b/gone.txt
deleted file mode 100644
--- a/gone.txt
+++ /dev/null
@@ -1 +0,0 @@
-deleted
diff --git a/image.bin b/image.bin
Binary files a/image.bin and b/image.bin differ
diff --git "a/\\346\\265\\213.txt" "b/\\346\\265\\213.txt"
new file mode 100644
--- /dev/null
+++ "b/\\346\\265\\213.txt"
@@ -0,0 +1 @@
+new
`;
const files=parseDiff(diff);
assert.deepEqual(files.map(f=>[f.path,f.status]),[["src/a b.txt","M"],["nested/new.txt","R"],["gone.txt","D"],["image.bin","M"],["测.txt","A"]]);
assert.equal(files[0].added,1);assert.equal(files[0].deleted,1);assert.equal(files[3].binary,true);
const view=renderDiff({diff,changed_files:[]},"gone.txt");
assert.ok(view.html.includes("-deleted"));assert.ok(!view.html.includes("+++ literal marker"));
assert.ok(renderDiff({diff,changed_files:[]},"missing").html.includes("+++ literal marker"));
});
test("HTML in paths and content is escaped",()=>{
const diff="diff --git a/<script>.txt b/<script>.txt\n--- a/<script>.txt\n+++ b/<script>.txt\n@@ -1 +1 @@\n-old\n+<img src=x>\n";
const view=renderDiff({diff,changed_files:[]});
assert.ok(!view.html.includes("<script>"));assert.ok(!view.html.includes("<img src=x>"));assert.ok(view.html.includes("&lt;img"));
});
test("empty diff has an empty state",()=>{assert.equal(parseDiff("").length,0);assert.ok(renderDiff({diff:"",changed_files:[]}).html.includes("没有代码差异"));});

test("compact single-child directories and keep files and branching boundaries",()=>{
const paths=["src/main/java/a.txt","lib/deep/one.txt","lib/other/two.txt","mixed/root.txt","mixed/sub/deep/three.txt"];
const diff=paths.map(path=>`diff --git a/${path} b/${path}\n--- a/${path}\n+++ b/${path}\n@@ -1 +1 @@\n-old\n+new\n`).join("");
const view=renderDiff({diff,changed_files:paths});
assert.ok(view.html.includes('>src/main/java/</summary>'));
assert.ok(view.html.includes('>lib/</summary>'));
assert.ok(view.html.includes('>mixed/</summary>'));
assert.ok(view.html.includes('>sub/deep/</summary>'));
assert.ok(view.html.includes('data-path="src/main/java/a.txt"'));
});
