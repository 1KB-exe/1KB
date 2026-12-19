# Bootstrap and icon-capable Crinkler format

Source and tests are authoritative. Measurements use `src/1KB-logo.ico`,
the optimized 171-byte 32×32 `RT_ICON` and its 20-byte group. Sizes exclude identity.

## Current sizes

| Representation | GUI | Console |
|---|---:|---:|
| Bootstrap-specific Crinkler core | 396 | 415 |
| Serialized iconless image, including decoder-safety byte | 397 | 416 |
| Resource-capable core before icon insertion | 440 | 459 |
| Final icon image before configuration, including safety byte | 704 | 723 |

The fixture adds 307 bytes: 44 for the resource-capable core, 72 for metadata,
171 for the image and 20 for the group. See `icon-png-optimizer.md`.

Both decoders require one zero byte
between their stream and arbitrary configuration. The arithmetic decoder can
read one byte past the packed stream; without the zero, valid overlay prefixes
change that read-ahead and some recompressed overlay shapes fail. The byte is
therefore required for every iconless and icon-bearing serialization.

Tiny launchers store the last two codec bytes in DOS bytes 2..3 instead of
appending them. The one-byte built-in stores 00 C0 there and ends at the
guard. Readers reassemble a bounded tail, check the guard and decode normally.
Conventional launchers retain the complete codec record at EOF.

## Bootstrap reductions and private ABI

The x86 assembly now:

- calls `ExitProcess` so surviving URLMon threads cannot hold the image open;
- obtains the temporary directory with `GetTempPathW` and appends the one-byte
  runtime name directly into zeroed storage;
- first starts the fixed cached runtime, and only on failure asks URLMon for a
  completed cache-file path instead of downloading over the fixed path;
- places zeroed process structures after the path and aliases `STARTUPINFOW`
  with `PROCESS_INFORMATION`; both variants reuse the failed canonical path buffer for recovery;
- obtains `ProcessParameters.CommandLine.Buffer` from the customized Crinkler
  resolver instead of walking the PEB itself;
- decrements the unused low byte of `dwXSize` and checks parity for one retry;
- uses EDI for the path, ESI for scratch and EBP for zero. Console writes the
  child exit code directly into the stack argument for `ExitProcess`, initially
  set to the nonzero result of `CreateProcessW`.

The runtime recognizes execution from a noncanonical URLMon cache path, copies
and validates itself in a unique per-process staging file, flushes it, and
atomically replaces `%TMP%\r`. Concurrent first launches therefore race only
through atomic replacements of complete runtime files; no launcher mutex or
shared partial destination is needed. Once promoted, normal startup remains
network-independent. Runtime-update apply workers are dispatched before this
recovery promotion and retain their existing handoff protocol.

The checked-in Crinkler resolver enters the bootstrap with `EAX=0` and
nonvolatile `EBX=PEB.ProcessParameters`. Its signed-byte hash multiplier is
-117 for both import sets. Crinkler still checks each candidate
against current and known exports before linking. These are 1KB.exe private
contracts.
The assembly also intentionally relies on locally verified size-oriented
behavior: current Windows accepts a zero `STARTUPINFOW.cb`, reads the aliased
startup input before writing process output. Retest after platform changes.

`TINYIMPORT` itself can break if future Windows exports introduce a hash
collision; this is an upstream Crinkler tradeoff.

## Resource layout

The image retains Crinkler's zero sections, image base `0x400000`, four-byte
section/file alignment, fixed decompression target, tiny context compressor,
and `TINYIMPORT` resolver. The optional header is 120 bytes with three data
directories. An icon carrier is inserted at file/RVA 148; `SizeOfHeaders` and
the entry RVA are 411 for the fixture. The packed stream occupies 533..702
(GUI) or 533..721 (console), followed by the safety byte.

The resource root begins unaligned at RVA 132 inside the import directory. Its
16-byte header is also the import and resource data-directory fields. The
resource directory's nominal size is `0x20000`, encoding zero named entries and
two integer-ID entries in the overlapping root bytes. The mapped tree spans RVA
132..410.

Child directories overlap their ignored 12-byte prefixes with preceding data.
The group's reserved WORD shares the high half of its data size. Its final
four bytes double as the icon language directory's counts (0 named, 1 ID).
The high WORD of the icon data-entry offset supplies the other zero count.
The two data entries reuse their ignored code-page/reserved fields for data.
This leaves 72 metadata bytes in the 263-byte carrier.

The tree exposes one integer-ID `RT_ICON`, one integer-ID `RT_GROUP_ICON`, one
language per leaf, and group-to-icon ID 1.

## Crinkler adaptations

Both tools are based on Crinkler commit
`afc007676157e216bf06227c021f7c2a88da9448` (3.0b, 2026-07-30):

- `third_party/crinkler-bootstrap/` changes `import20_1k.asm` to establish the
  private entry ABI while retaining the upstream tiny header.
- `third_party/crinkler-icon/` has the same import change and an altered
  `header22_1k.asm` with resource fields and cross-carrier trampolines.

The altered modules, source patch, upstream license, binary, provenance, and
rebuild instructions are kept together in each directory. Builds use
`/OVERRIDEALIGNMENTS` for virtual-only GUI/console offset 256 and
`/ORDERTRIES:1000`. These offsets improve compressed addresses without adding
physical data.

`tools/benchmark-bootstrap-cores.cmd` assembles only the two bootstrap objects,
links all four cores, emits HTML reports, and prints physical sizes. The iconless
header/depacker costs 226 physical bytes; the resource-capable one costs 270.
The latter no longer needs the zero immediates and padding that overlap PE
directories in the iconless decoder. A separate zero safety byte terminates each
serialized core before arbitrary overlay data.

### Measured hash/resolver search

Physical output, not raw instruction count, selected the result:

- The previous specialized multipliers 67/91 produced 409/427 iconless and
  463/481 resource-capable cores with the former mutex-based import sets.
- Exhaustive signed-byte measurement selected -117. A repeated search after
  replacing the mutex imports and `URLDownloadToFileW` with
  `URLDownloadToCacheFileW` kept -117 as the joint GUI/console winner, producing
  400/416 and 454/470. It is collision-free for both exact import sets.
- Encoding the two PEB list walks as shorter `[eax]` loads reduced raw code by
  two bytes in an earlier bootstrap, but worsened every compressed core.

## Local validation

Validated on x64 Windows build **10.0.26200.8875** under WOW64, Intel Core
i7-12700:

- raw GUI execution and console exit-code 37 forwarding across path lengths;
- representative overlays with the decoder-safety byte;
- missing-runtime recovery download and atomic promotion to `%TMP%\r`;
- missing-runtime download failure returning 1;
- builder generation, runtime handoff, installation, and background update;
- `LoadLibraryExW`, resource APIs, `ExtractIconExW`, and `SHGetFileInfoW` icon
  retrieval.

No other Windows build or ARM64 system was tested.
