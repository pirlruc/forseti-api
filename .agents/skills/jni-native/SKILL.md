---
name: jni-native
description: 'Prove JNI-* gates before finishing JNI or NDK edits. Use when editing files that match: **/src/main/cpp/**,**/jni/**,**/*jni*,**/Android.mk,**/Application.mk.'
paths: '**/src/main/cpp/**,**/jni/**,**/*jni*,**/Android.mk,**/Application.mk'
disable-model-invocation: true
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

Cursor applies the matching `.cursor/rules` file by glob and does not auto-invoke this skill. Antigravity follows it when the description matches. Claude Code reads `.claude/rules/` instead.

# JNI and NDK

When the change crosses JNI, a C++ exception does not leave an `extern "C"` boundary (JNI-API-001). A local reference has an owner. The hot path does not allocate per frame (JNI-PERF-001). Host sanitizers run before the NDK build (JNI-BUILD-001).

This rule applies beside [cpp-quality-gates.mdc](../../../.cursor/rules/cpp-quality-gates.mdc) when the file is JNI. Policy: [guardrails-compliance.mdc](../../../.cursor/rules/guardrails-compliance.mdc).
