# Double Check

Double Check hides the private details in your papers before you share them with anyone, including an AI tool. It runs on
your own computer, and your papers stay there. It is free, for a business and for a person at home.

It reads PDF, Word, Excel, CSV and text files. With a scan reader added, it also reads scanned PDFs and photos (JPG or PNG).

## Start it

You need Windows 10 or 11 and [Python 3.12 or later](https://www.python.org/downloads/).

1. On this page, press the green **Code** button, then **Download ZIP**.
2. Right-click the downloaded file, choose **Extract All**, and open the folder that comes out (its name starts with
   `the-double-check`). If there is another folder of the same name inside it, open that one too.
3. Double-click **Start Double Check.cmd**. The first start sets it up, once, and needs the internet for that.
   Windows may ask first, because the file came from the internet: press **Run**, or **More info** and then **Run anyway**.
4. Double Check opens in your browser. Keep the black window open while you use it.
5. Home first asks what you will use it for. You can change that later in **Settings**.
6. Drop a paper in, or press **Try three made-up ones** first. Say whose papers they are and press **Use this name**: that name is
   hidden wherever it stands. You can also press **Leave it out**.
7. When it has been read, open **Review**. It shows the paper with the private details it found hidden.
8. Look through it and fix what you want to fix. Then press **Confirm redactions** and **Send the clean copy**. The clean copy goes
   into the `safe` folder (see below).

You can also start it from a terminal in this folder:

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m doublecheck
```

## Add a scan reader

Typed papers need nothing more. To read scans and photos, open Home, go to **Models**, and press **Install** beside
Qwen3-VL 4B. Read the license, tick the box, and press **Download and install**. It also finds names that the rules miss in typed
papers.

- It is not in this folder. It comes from the people who make it, and Double Check says who they are, how large it is and
  under which license before anything is downloaded.
- The download is about 3 GB. It needs 6 GB of free memory to start reading, and used about 5 GB on our computer.
- A graphics card is not needed. Double Check uses yours if it can.
- Every file is checked. If the download is cut off, start it again and it goes on from where it stopped.
- When it says it is added, close Double Check and start it again.

**How long a paper takes.** On our computer, with its graphics card (an NVIDIA RTX 3060 Ti), a scan or photo of one page took about
30 seconds and a scan of five pages took 55. Without the card, one page took about a minute and a half to two minutes. We have
not timed other computers.

Without a scan reader, a scan or a photo is handed to you whole: Double Check hides nothing on it and says so, and you mark what is
private by hand.

OCRia-nano, in the same list, is a small third reader (about 143 MB to download). It checks the other two and is not needed. The
times and results on this page are without it.

The same thing from a terminal:

```
.venv\Scripts\python -m doublecheck get-model --which qwen
```

## Try a scan and a photo

The `examples` folder holds a made-up scan (`supplier-scan.pdf`) and a made-up phone photo (`repair-photo.jpg`). Both belong to
a made-up bakery. To give Double Check its name, pick **Business** when Home asks what you will use it for, press **Try three
made-up ones**, then **Use this name**. After that, drop these two in, choose Juniper Lane Bakery LLC and press **These are theirs**.

## Scans and photos

Two different readers read every page. Where they do not agree on a word, a date or an amount, the clean copy says
`[NOT SURE]` there, not a guess. Nothing was hidden at that place. Press it in Review to see what each reader read, beside the
picture. If it is an amount, you can type the right one there.

- **Scan at 300 dpi.**
- **Send photos at full size**, about 3,300 pixels on the long side or more, with the whole page in the picture. If an iPhone
  saves the photo as HEIC, save it as JPG first.
- **Forms with boxes side by side** may be left for you to read whole. Our made-up wage form was.
- **Handwriting.** Our last trial had four made-up pages set in handwriting typefaces, not written with a real pen. Three were
  read: all 15 amounts came through right, no wrong word was passed on as sure, and no first name was left readable. The fourth was
  left for a person to read whole, because only one of the two readers saw one of its figures. We have not tried real handwriting.
  It is harder, so read those pages yourself.

## Where things are kept

Your papers, what was hidden in them and the clean copies are in `%LOCALAPPDATA%\Double Check`. Only the clean copies, in the
`safe` folder there, are meant to leave your computer. The scan readers are there too, in `scan`. To take Double Check off your
computer, delete that folder and this one.

Double Check goes online for two things only: its parts at the first start, and a scan reader when you ask for one.

## What it does not promise

No tool finds everything, so look before you share. It is weakest on a first name standing alone, such as `Ward picked up the
paint`. In our last trial, 12 made-up papers with the scan reader, 3 first names were still readable in the clean copies. Review had
marked every one. Above **Confirm redactions** it says how many words may be names. They stay in the clean copy unless you hide them,
so read those lines.
It can also hide too much: on one of the 12 papers it hid the name of a shop. Double Check is not legal advice.

## More

- [What it is built from, and the licenses](THIRD-PARTY.md)
- Our own code is under the [MIT license](LICENSE).

Found a problem? Open an issue, and never put a real paper or anyone's details in it.

[Buy Asher a pup cup](https://cash.app/$wilsonp25). Saved you time? A portion of every tip goes to Asher's PupCup Fund.
