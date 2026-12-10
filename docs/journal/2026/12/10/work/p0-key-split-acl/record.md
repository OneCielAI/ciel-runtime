---
type: work-record
title: The ledger split no longer leaves the P0 assignment key unreadable
description: 96a13db copied the device P0 key with shutil.copyfile, so the split copy inherited the folder ACL and every P0 reacquire/spawn refused with "P0 assignment key recovery required (acl_invalid)"; the split now copies it privately and router start repairs earlier copies
tags: [work, parallel, p0, ledger, grant, kimbob]
timestamp: 2026-12-10T23:00:00Z
---

# Goal

Grant (ganti-ai, router 8872) showed "P0 assignment key recovery required;
reacquire blocked" after it moved to 98c8b4b on 2026-12-10. User order: "grant
최대한 빨리수정할것".

# Evidence

- Grant's router reports `0.2.51-theta.20261210-210030.98c8b4b`; its P0 goal
  n281 is blocked with leases `waiting_input 1, submitted 1`
  (`/ca/work/api/v1/parallel`). Grant's files are ACL-denied to this user, so
  its key file itself was not read.
- On this machine the same build split kimbob's workspace (7999f7d25fa1). Read
  with the product's own validator: the device key is `valid` (3 exact ACEs);
  the split copy is `acl_invalid` with 4 inherited ACEs (flag 0x10), and its
  bytes equal the device key.
- Cause: `work_ledger_location.split_from_device` (96a13db) copied every
  `work-p0-*` sidecar with `shutil.copyfile`. The P0 key must carry exactly
  SYSTEM, Administrators and the owner with no inheritance; a copied file takes
  the folder's inherited ACL, so `P0AssignmentKeyStore.read` refuses it.

# Change

- The split copies the P0 key through `_copy_p0_key`: a valid device key is
  written to a private temporary file, restricted with the store's own ACL
  hardening (0600 on POSIX), linked into place and read back. An invalid device
  key is copied as it is, so the fail-closed check still refuses it.
- `_repair_split_p0_key_acl`, run when the router starts and finds the
  workspace already split: only when the copy fails solely with `acl_invalid`,
  the device key is fully valid, and the copy's bytes are exactly the device
  key's, the copy's ACL is restricted again and read back. Any other state is
  left for the operator (no key is created, replaced or rotated).

# QA

- `tests/test_work_ledger_location.py` (15): the split key reads valid; an
  inherited-ACL copy is repaired on the next start; a copy with different bytes
  and a copy of an invalid device key are not repaired. Windows and Linux.
- Linux: `test_work_ledger_location`, `test_assignment_key_coordinator`,
  `test_session_backup`, `test_architecture_contracts`: 331 tests OK.
- Real router start, isolated profile ([driver](evidence/p0-key-acl-router-e2e.py),
  [result](evidence/router-e2e-fix.json)): a workspace split the old way
  (copyfile) went `acl_invalid → valid` with bytes unchanged; a copy with
  different bytes stayed `acl_invalid`.

# Effect

The repair runs at router start, so Grant and kimbob need the new build and a
router restart. Grant's install path is ACL-denied to this user.
