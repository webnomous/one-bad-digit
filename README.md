# One Bad Digit

A three-degree tilt added **$300** to a fictional print bill. Tesseract read $431.75. The page says $131.75.

Which number should the next worker see? Both. This demo keeps the original reading, asks a person to check the print, and saves their correction separately. A new worker can pick up the review from a receipt even after the first worker has exited.

[Try the recorded run](#try-the-recorded-run) · [Run locally](#run-locally) · [Use an Archil disk](#use-an-archil-disk) · [Check the evidence](#check-the-evidence)

![Page three of the live review. The printed total is $131.75, the OCR result is $431.75, and the batch total is withheld.](review.jpg)

## Try the recorded run

Download the repository with **Code → Download ZIP**, extract it and open `index.html` in a browser. It works offline with JavaScript enabled. This version plays back a real Archil run and checks what you type in the browser.

1. Four invoices balance at **$418.01**. Page three is on hold. Open the other pages or choose **Full page** to inspect the source.
2. Choose **Reopen in a new worker**. The original worker’s temporary file is gone. The review is still there.
3. Try entering `431.75`. The checker rejects it. Read [the print](page-03.png) and enter `131.75` instead. The 35 booklets cost $3.25 each, with an $18 setup charge.
4. Choose **Verify in a new worker**. The five invoices now balance at **$549.76**. Inspect the receipt and compare the worker IDs with the checksum of the original scan.

## Run locally

From the extracted directory, run the following with Python 3.9 or newer. The local version uses the standard library.

```sh
python3 desk.py
```

Open the loopback URL printed in the terminal. Start with **Check five pages**. Each action launches a fresh local Python process. The records stay under `.reviews/` by default. Use `--local PATH` to choose a folder. Press Ctrl+C to stop the server.

## Use an Archil disk

The live version runs the same [worker](worker.py) through [Archil serverless execution](https://docs.archil.com/compute/serverless-execution). Use a dedicated empty disk in a supported region. We used a public AWS region, Python on macOS for the client, and Linux x86-64 on Archil.

1. Use the [Archil CLI](https://docs.archil.com/reference/archil-npm-cli) with a compatible version of Node.js. We used the npm package `archil@0.2.8`, which includes `disk@1.21.1`.
2. Sign in on a trusted computer. The CLI saves a credential locally. Check the selected workspace, disk and [usage limits](https://archil.com/pricing) before starting.
3. Substitute the name of your disk in the last line.

```sh
npm install -g archil@0.2.8
archil login
python3 desk.py --disk YOUR_DEDICATED_DISK
```

Each action calls `archil disk exec` once. The shortest review takes four calls. A correctly formatted but wrong amount also uses a call. The local web server caps a live session at 32 calls. The CLI below has no such cap. Checkpoints stay on your disk after the session ends.

| Action | What crosses the handoff | What the new worker does in `/mnt/archil` |
| --- | --- | --- |
| Scan | Five saved word tables and image digests | Rebuilds the fields, checks line amounts in cents and writes `scan.json`. Leaves a marker in `/tmp`. |
| Reopen | Batch ID and SHA-256 digest | Reads the checkpoint, compares its digest, repeats the checks and looks for the temporary marker. |
| Correct | Receipt, page, typed amount and image digest | Checks the source and the arithmetic. Writes `correction.json` only for a matching decision. |
| Verify | The original receipt | Reloads both files, rechecks the decision and recomputes all five pages. |

Every scan gets a new `one-bad-digit-<batch>` directory. The worker creates each record once. It never edits the first reading. The page images stay on the client.

### Resume after closing the browser

Run the scan below or copy the receipt from an existing review. Use the same storage location for each command. For Archil, put `--disk YOUR_DEDICATED_DISK` immediately after `relay.py` on **every** line. For a custom local folder, put `--local PATH` there instead.

```sh
python3 relay.py scan
receipt='PASTE_THE_FULL_RECEIPT_HERE'
python3 relay.py resume "$receipt"
python3 relay.py correct "$receipt" 3 131.75
python3 relay.py resume "$receipt"
```

A receipt identifies a checkpoint. Access to the corresponding disk or folder is still required. If a live request is interrupted, reopen the review to see which records were saved.

## Check the evidence

```sh
python3 -B -m unittest -v
```

The 15 offline tests cover the observed misread, missing and duplicate pages, bad decimals, conflicting writes, altered records and swapped receipts. They also recreate the 18,469-byte scan checkpoint from the saved data and verify all five successful replies in [the recorded run](events.js). The recording includes a rejected entry and an extra read after that rejection. The walkthrough shows a separate live run, so its batch ID and checksum differ. Job IDs are generated by the worker.

### Where the misread came from

We rendered five fictional invoices at 144 dpi, rotated each page three degrees counterclockwise and ran Tesseract 5.3.4 on emulated Ubuntu 24.04 x86-64. The [saved tables](captures.json) contain the original word positions, scores and text. The Archil worker reads these tables. It needs no OCR installation or model API.

To compare your own Tesseract output on the same page, use the English language data and run this optional command.

```sh
OMP_THREAD_LIMIT=1 tesseract page-03.png stdout -l eng --psm 6 --dpi 144 -c thresholding_method=0 tsv
```

Our run gave the wrong total a word score of 89.78. That score is not a probability. Results can vary by build and language data.

This is an experiment with one fixed layout. Two wrong values can balance. The checksums help detect changed files, but someone with write access could replace records. There is no customer data, payment connection or general invoice upload.

Built by **Webnomous** for the [Archil Holiday Hackathon](https://archil.com/holiday-hackathon). We used an existing fictional test set to build this new review workflow, with AI assistance for implementation and the walkthrough.
