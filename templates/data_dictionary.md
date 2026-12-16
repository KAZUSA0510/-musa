# Case-specific cleaning rule worksheet

Complete this worksheet from the actual case evidence before processing. Do not
copy illustrative token meanings or units into another dataset.

## Source identity

- case_id:
- source file and SHA-256:
- original publication/table/page locator:
- aggregate table description:
- dictionary/workorder versions:
- known encoding and delimiter, with evidence:

## Field-level rules

| Source column | Target column | Aggregate meaning | Type | Raw unit | Target unit | Exact factor and offset | Missing token -> semantics | Valid range in target unit | Problem action | Rule/source locator |
|---|---|---|---|---|---|---|---|---|---|---|
|  |  |  |  |  |  |  |  |  |  |  |

## Duplicate policy

- Declared real key(s):
- Authorized key normalization:
- Exact storage duplicate action:
- Conflicting payload action:
- Retention rule and tie handling:
- Rule/source locator:

## Explicit cell exceptions

| Source row/key | Source column | Raw value | Authorized cleaned value/action | Reason | Rule/source locator | Verification |
|---|---|---|---|---|---|---|
|  |  |  |  |  |  |  |

## Workorder consumption checklist

| Workorder item | Rule ID or justified rejection | Output/audit evidence | Status | Unresolved limit |
|---|---|---|---|---|
|  |  |  |  |  |

## Final consistency checks

- [ ] True zero is distinct from every missing/qualitative code.
- [ ] No missing or invalid published value was imputed.
- [ ] Censored qualifiers and thresholds remain recoverable.
- [ ] Unit factors and valid ranges use the declared units.
- [ ] Duplicate retention/exclusion follows an explicit rule.
- [ ] Every changed cell has raw/cleaned values and evidence.
- [ ] Input rows equal cleaned plus excluded rows.
- [ ] Report counts were recomputed from delivered artifacts.
- [ ] All original output_contract fields and exact case_id are present.
- [ ] Failed queries, unreadable sources, and unresolved conflicts are explicit.
