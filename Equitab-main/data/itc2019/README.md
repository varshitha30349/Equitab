# ITC-2019 official instance files

The 36 official International Timetabling Competition 2019 instance files.

**The `.xml` files themselves are deliberately NOT committed.** They are
292 MB in total, they are third-party competition data rather than this
project's work, and this repository lives inside a synced OneDrive folder where
a 292 MB addition to `.git` would be felt. `.gitignore` excludes
`data/itc2019/*.xml`.

What IS committed is `SHA256SUMS`, which pins the exact files every result was
measured against. That is what makes a result traceable without vendoring the
data.

## Verifying the files you have

From the repository root:

```bash
cd data/itc2019 && sha256sum -c SHA256SUMS
```

All 36 lines must report `OK`. A mismatch means the file is not the one any
recorded result was measured against, and nothing measured from it should be
compared with those results.

## Obtaining them

From the competition site, `itc2019.org`. Place them directly in this
directory, keeping the official file names, then run the check above.

## What was validated, and what was not

See `docs/itc2019-compatibility.md`:

* all 36 are well-formed and parse with no schema mismatch;
* all 36 load through `experiments.instances.provision()`;
* 28 carry a student body; **8 contain zero students** and are therefore
  timetable-only inputs with no per-student repair incidence;
* EQUITAB does not enforce ITC-2019 distribution constraints or room travel
  times, so **no unrestricted ITC-2019 feasibility claim is made**.

No experiment has been run on these instances.

Total: 36 files, 292,126,627 bytes.
