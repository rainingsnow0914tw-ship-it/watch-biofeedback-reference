# Two watch faces: Christmas (three looks taking turns) and New Year (opens by itself)

[繁體中文 →](watchfaces.md)

## What they look like

![Animation of the New Year watch face: a countdown 3, 2, 1 on a gift box, the lid flips away, cats jump out one by one, fireworks go off in the sky](img/watchfaces/newyear-unboxing.gif)

The New Year face, from 23:59:57 on 31 December to 00:00:16 on 1 January: a countdown 3, 2, 1, the lid flips away, the cats jump from the mouth of the box to their own places, and the fireworks start.

![The New Year face, one frame for each day from 1 January to 7 January: PP, Fei-Fei (肥肥), Bei-Bei (琲琲), Cha-Cha (茶茶), Lie-Lie (烈烈), Du-Du (嘟嘟) and DD sit at the very front in that order](img/watchfaces/newyear-seven-days.png)

![The three Christmas looks side by side: the cat in the snow globe, the snowy cottage, Christmas A-Bao (聖誕阿寶)](img/watchfaces/xmas-three-looks.png)

<sub>Every picture on this page is a frame computed on a PC from the watch face's rules. The numbers are for demonstration, and these are not photos of a real watch. The date and temperature text uses the PC's font; on the watch it is the watch's own font. For what has and has not been seen on a real watch, see "To be clear: how far it has been verified" below.</sub>

---

**In short.** Two Wear OS watch faces in Watch Face Format (no code, just images and one `watchface.xml` each): a Christmas face that holds three looks and switches every hour, and a New Year face that stays a wrapped gift box until midnight and then opens by itself. Source and build steps only; no prebuilt APK. The taps open screens of the watch app in this repo, so they do nothing without it. An earlier private build of the same images and essentially the same XML (the New Year one with one extra layer that is not published) ran on a Galaxy Watch Ultra 2; **the build in this repo (different package name, one layer removed) has not been installed on a real watch.**

Both are Watch Face Format: there is no code, and each face is one `watchface.xml` plus a stack of images. The canvas is 480×480, for a round screen. The images are AI-drawn watercolour cats and a character called A-Bao (阿寶); the cats are drawn after the seven in the author's home: PP, Fei-Fei (肥肥), Bei-Bei (琲琲), Cha-Cha (茶茶), Lie-Lie (烈烈), Du-Du (嘟嘟) and DD.

| | Christmas face | New Year face (its name on the watch is 「小禮物」, "Little Gift") |
|---|---|---|
| In one sentence | Three looks bundled together; it switches look by itself every hour on the hour | A wrapped gift box before New Year's midnight, which opens by itself when the new year arrives; after that, the seven cats take turns sitting at the front, one cat per day |
| Files | `watch-app/watchface/src/xmas/`; the source files of the three looks are in `watch-app/watchface/looks/xmas/` | `watch-app/watchface/src/newyear/` |
| Images | 224 | 142 |
| Build | `./gradlew :watchface:assembleXmasDebug` | `./gradlew :watchface:assembleNewyearDebug` |

Both use the same package name (`com.example.abaocatface`), so only one of them can be on the watch at a time.

## To be clear: how far it has been verified

| | Seen on a real watch | Not seen |
|---|---|---|
| **Christmas** | The same images and almost the same xml were worn on a Galaxy Watch Ultra 2 for a little over two days (the differences are the package name, the targets the taps open, and the phase of the ten lights in the A-Bao look: whole turns were subtracted, and the computed brightness is the same): it installs, the looks switch, the taps in the cottage and A-Bao looks respond, and it was used with the dim (always-on) version turned on | The two tap areas of the snow-globe look, the dim-version screen of each of the three looks, and the four options of the "Customize" menu: there is no record of these being confirmed one by one. Battery drain was not measured |
| **New Year** | The copy on the real watch has one more layer than the one here, a small animation that is not published; otherwise they are the same. Seen: before New Year's midnight it is a gift box, with the year and the number of hours left on the tag (so the year can be read, and the countdown is a whole number); after midnight the box is open and the seven cats are there; while it is being worn, the dim version shows a picture | The taps on the heart and on the little flower. Whether the fireworks in the ten minutes after midnight played as designed. The seven-day rota has only got through its first day. The decorations for the two holiday periods in February have not reached their dates yet. The step lanterns |
| **Built from this repo** | An install file can be built on a Windows PC; the xml inside is the same as the source, and the number of images is right | **Not installed on any real watch.** The package name and the targets the taps open have both been changed, and the New Year version with one layer removed has also never been on a watch on its own |

The places where it "changes by itself" (switching look on the hour, opening at midnight, the seven-day cycle, what is hung up on which days): `tools/test_build_watchface.py` feeds fake moments into every expression and looks at which branch has its turn at that moment. That is computed, not seen on a watch.

One thing about the dim version is not the watch face's doing: when the watch leaves the wrist, Samsung does not draw the dim version at all, and the screen is completely black. To see the dim version you have to be wearing the watch.

## The Christmas face

Three looks, in a fixed order:

| Hour | Look | What moves | Battery |
|---|---|---|---|
| 0, 3, 6 … 21 | **The cat in the snow globe**: a cat in a Santa hat lying on a snowy slope; a different cat every 10 minutes | When you raise your wrist the snow swirls once (an animation that plays only once), the cat blinks and kneads, a sleigh flies past, and the snow falls toward the side your wrist tilts to | 20 bulbs around the rim, 5% each |
| 1, 4, 7 … 22 | **The snowy cottage**: a log cabin and a Christmas tree, with cats in the window, at the door, on the roof and on the moon | The cats take turns blinking, an orange cat flies past on a sleigh, the chimney smokes, and the lights on the tree come on in three groups in turn | 10 bulbs around the rim, 10% each |
| 2, 5, 8 … 23 | **Christmas A-Bao**: A-Bao in the middle of a wreath, with a cat peeking out from behind a snowdrift; a different cat every 5 minutes | The cat hides and comes out again, A-Bao turns to look at it and then smiles, and a light runs around the wreath | 20 bulbs on the wreath, 5% each |

| The cat in the snow globe | The snowy cottage | Christmas A-Bao |
|---|---|---|
| ![Christmas face, "The cat in the snow globe": an orange cat in a Santa hat lying on a snowy slope, time 21:08](img/watchfaces/xmas-snowglobe.png) | ![Christmas face, "The snowy cottage": a log cabin and a Christmas tree, cats in the window, at the door and on the moon, time 22:08](img/watchfaces/xmas-cottage.png) | ![Christmas face, "Christmas A-Bao": A-Bao in a Santa hat in the middle of a wreath, a cat peeking out from behind a snowdrift, time 23:08](img/watchfaces/xmas-abao.png) |

<sub>Frames computed on a PC from the watch face's rules. The numbers are for demonstration.</sub>

- **The rule for taking turns** is "the current hour, remainder after dividing by 3", so it switches on the hour. The lit screen and the dim screen are always the same look.
- **To stay on one look**: long-press the watch face → Customize → 「看哪一款」 ("Which look"), and choose anything other than 「輪流」 ("Take turns").
- **Dim version**: each look has its own line drawing, and the time is in thin-line digits. The lit layer and the dim layer are two groups that switch with each other.
- **The digits of the time are images**, not a font: each position picks one of ten images. Fonts are a different width on every watch; with images, the width does not drift. The date and the temperature use the watch's own font.
- **Where to tap**: each look has exactly two tap areas.
  - Call (opens the watch app's `CallActivity`): in all three looks it is the heart.
  - Talk (opens `TalkActivity`): tap the bell in the snow-globe look, the cottage in the cottage look, and A-Bao's face in the A-Bao look.

What the three looks are like when dim:

![The dim versions of the three Christmas looks side by side: a thin-line cat face on black, a cottage and a Christmas tree, a Santa hat; the time is in thin-line digits](img/watchfaces/xmas-always-on.png)

## The New Year face

This one was written for 2027: the condition for opening, the holiday dates, and the "2026 → 2027" and "2027" in the images are all hard-coded. If you want to change it to another year, the places to change are listed in the [last section](#changing-it-yourself).

| When | What you see |
|---|---|
| December 2026 | A wrapped gift box; the tag reads "2026 → 2027". One cycle every 20 seconds: the box shakes once, a pair of ears pops out of the gap, a tail slides out at the side, and each of them goes back in |
| 31 December | The tag gains a countdown line: how many hours are left, changing to minutes in the last hour |
| The last minute | The whole tag is replaced by the countdown in seconds; in the last ten seconds the box shakes once a second, and in the last three seconds the lid jumps higher and higher |
| 1 January, 00:00 to 00:10 | The lid flips away, the cats jump one by one from the mouth of the box to their own places, and seven fireworks first go off in a volley and then take turns. Before each minute ends the box wraps itself up again, and it opens once more in the next minute, ten times in all, so you still get to see it if you miss the first time |
| The rest of 1 January | Night sky, rooftop, seven cats, "2027" hanging in the sky, small fireworks on both sides; A-Bao peeks out from behind the roof ridge every 30 seconds |
| Every day after that | The seven cats take turns sitting at the front, one cat per day, with the other six in the back row; each cat has its own little action (sneezing, a meow, standing up, kneading, pouncing toward you) |
| Two periods in February | Two more seasonal looks switch in by themselves in February. They are deliberately not described here, neither which days nor what they look like (a surprise for the watch's owner); this will be filled in once they have passed. If you can't wait, you can read the xml directly |

| 31 December, 4 hours to go | The moment of the new year | 1 January, daytime |
|---|---|---|
| ![The New Year face before it opens: a red gift box, the tag reading 2026 → 2027 and 4 hours to go](img/watchfaces/newyear-gift-box.png) | ![Animation of the New Year face: a countdown 3, 2, 1, the lid flips away, the cats jump out, fireworks](img/watchfaces/newyear-unboxing.gif) | ![The New Year face on 1 January: night sky, rooftop, seven cats, 2027 hanging in the sky](img/watchfaces/newyear-jan-1.png) |

<sub>Frames computed on a PC from the watch face's rules. The numbers are for demonstration.</sub>

Always there:

- **Time** (digits put together from images), **date**, and **temperature** (written on the heart on the left).
- **Battery**: 20 small lights around the rim, alternating red and gold, 5% each. At 20% and below the whole ring turns red.
- **Steps**: small lanterns on either side of the date. One lights up for every 1000 steps, six at most, lighting from the middle outward. The ones not yet lit are not drawn, so there is no row of empty slots.
- **Where to tap**: the heart on the left calls (`CallActivity`), and the little flower with a microphone on the right talks (`TalkActivity`). Tapping the gift box itself does nothing.
- **Dim version**: while it is wrapped, a line drawing of the box; after it opens, a line drawing of the cat on duty that day.

Battery and steps, three cases side by side:

![Three frames of the New Year face side by side: battery 78% with a red-and-gold rim and 3 lanterns; battery 15% with the rim turned red and 6 lanterns; battery 100% and 320 steps with no lanterns](img/watchfaces/newyear-battery-steps.png)

What it looks like when dim (before opening, and three of the days):

![Four dim-version frames of the New Year face side by side: line drawings of the gift box, PP, Fei-Fei (肥肥) and Cha-Cha (茶茶); the time is in thin-line digits](img/watchfaces/newyear-always-on.png)

**If you are only installing it now**: after 1 January 2027, what you see once it is installed is the opened state straight away. To see the gift box and the countdown, move the year later as described in the [last section](#changing-it-yourself).

If it is still installed from 2028 on, the box will not wrap itself up again, and the fireworks and holiday decorations will not replay; what remains is the seven cats taking their daily turns.

## Taps need the watch app

The watch face itself cannot make calls, and it cannot listen to anyone speak. A tap area does one thing only: it asks the system to open a certain screen of another app. These two faces are written for the watch app in this repo:

```
com.example.watchbridge/com.example.watchbridge.CallActivity    call
com.example.watchbridge/com.example.watchbridge.TalkActivity    talk
```

- **If that app is not installed on the watch, tapping does nothing at all, and there is no error message either.** The time, date, temperature, battery, steps and everything that moves do not need it.
- The call screen opening does not mean the call goes through: the PC also has to create a pass and deliver it to the phone; see [`watch-call.md`](watch-call.md).
- If the package name of the watch app has been changed, the watch face has to be changed to match, otherwise tapping likewise does nothing:

  ```
  python tools/build_watchface.py --app-package com.yourname.watchbridge
  ```

## How to build

You need JDK 17 and the Android SDK (installing Android Studio gives you both), the same as for building the two apps; see [`BUILD.md`](BUILD.md).

```
cd watch-app
./gradlew :watchface:assembleXmasDebug       # Christmas
./gradlew :watchface:assembleNewyearDebug    # New Year
```

The install file ends up in `watch-app/watchface/build/outputs/apk/<xmas or newyear>/debug/`. The repo does not contain prebuilt install files.

If you have changed the source files of the three Christmas looks, or want to run a check before building:

```
python tools/build_watchface.py            # reassemble the rotating version, then check both faces
python tools/build_watchface.py --check    # check only
```

## How to install on the watch

There are two routes, and both need the build done on this PC first. **With the install files built from this repo, neither route has yet been tried on a real watch.**

1. **Install directly with adb.** The watch has to have wireless debugging on and be connected to the PC (the watch shows up in `adb devices`).

   ```
   adb -s <watch serial number> install -r watch-app/watchface/build/outputs/apk/xmas/debug/watchface-xmas-debug.apk
   ```

2. **Over Bluetooth.** If the watch already has the watch app from this repo, the file can be sent over through the phone, without turning on wireless debugging: [`bluetooth-update.md`](bluetooth-update.md). The watch app accepts only two package names: one is its own, the other is the watch face package written in `FACE_PKG` in `UpdateService.kt`. The watch face's package name has to be the same as that value for it to be accepted.

Once it is installed, look for 「聖誕錶面」 ("Christmas face") or 「小禮物」 ("Little Gift") in the list for changing watch faces on the watch.

- **Version code**: the system does not accept one that is lower than the copy on the watch. Christmas is 11 and New Year is 13, so going from Christmas to New Year can be installed straight over the top; to go from New Year back to Christmas, first remove this watch face on the watch, or use `adb install -r -d`.
- **Signing**: the debug build uses this PC's own key. Build on a different PC and the signature is different; the old one has to be removed first before it will install.

## Why it is done this way

When a watch face file is written wrong, the watch does not report an error. It just goes completely black, or one part quietly disappears. Every item below came about that way.

- **The three looks are picked with `<Condition>`, not hidden with opacity.** What is inside a `<Compare>` can be seen, moves and receives taps only when its expression holds. Setting the opacity of the two looks whose turn it is not to 0 looks the same, but their tap areas are still there, and a finger will tap things it cannot see.
- **The value of the customization menu is text.** The expression has to be written `[CONFIGURATION.look] == "1"`, with the quotes. Writing `== 1` does not report an error; it is simply never true.
- **The specified ones go first, and taking turns goes last as the fallback.** If the watch ever cannot read the customization value, the result is that it keeps taking turns, not a completely black screen.
- **"Customize" needs three things together**: the options in the xml, the text of the options in `strings.xml`, and `Editable` turned on in `watch_face_info.xml`. Without `Editable`, a long-press has no "Customize"; with `Editable` on but no options, the editing screen is said to crash. That second half was avoided on that basis; it was not tried the other way round.
- **The small images of the menu have to add up to less than 50,000 bytes.** This is an AndroidX limit (the small images are sent to the phone over Bluetooth). What happens above it was not tried; they were simply made smaller: 112×112, reduced to 128 colours.
- **Every `<Condition>` has a `<Default>`**; a branch that wants to draw nothing gets a 2×2 transparent image. `<Compare>` and `<Default>` can each hold only one thing; to put several things in, wrap them in a `<Group>` first.
- **Everything lit is wrapped in one group and everything dim in another**, and the switch between lit and dim hangs only on those two layers. The bulbs and the blinking are already animating opacity; hang the switch on every single image and the two would overwrite each other.
- **For anything that loops, the period divides 60 evenly.** `[SECOND_MILLISECOND]` goes back to zero every minute; if the period does not divide evenly, it jumps at the moment the minute rolls over.
- **The direction of wrist tilt**: when the wrist tilts to the right, `[ACCELEROMETER_ANGLE_X]` is positive. For the snow to fall toward the low side, the image has to turn in the negative direction. Two of the looks had this backwards at first.
- **The images of the Christmas face are made at 1.5 times the frame.** The canvas is 480, but the screen actually has more pixels than 480; produce the images at the size of the frame and they go blurry once enlarged. When an image and its frame are different sizes, the watch scales it to fill by itself.
- **The New Year face only uses ways of writing that have run on a real watch**: `==`, `<`, `>`, `>=`, `&&`, `||`, one level of ternary, `clamp`, `floor`, `fract`, `sin`, `round`. It does not use `!=`, `<=` or a standalone `!`; when the condition of a ternary contains `&&`, the whole thing is wrapped in parentheses. This is not to say the other ways certainly do not work; they were not tried, and a gift only gets one chance.
- **The condition for opening has two halves**: `([MONTH] >= 1 && [MONTH] < 12) || ([YEAR] >= 2027)`. The second half is the normal path. The first half is insurance: if the watch cannot read the year, it still opens on 1 January; if the month reads as 0, it stays wrapped and does not show early.
- **The year on the tag doubles as a probe.** That line is drawn only when `[YEAR] > 2025`. If you can see it after installing, you know this watch can read the year.
- **The holiday scenes are all tied to `[YEAR] < 2028`.** Without that, the whole set would replay on 1 January of the following year, with 2027 still hanging in the sky. It is "less than 2028" rather than "equal to 2027" because it still has to play when the year reads as 0.
- **Which cat's turn it is today** is worked out from the month and the day as "which day of the year", then the remainder after dividing by 7, using only `[MONTH]` and `[DAY]`. Every year starts from the first cat on 1 January.
- **The countdown number is wrapped in `round()`**, so that the watch draws it as 4, not 4.0.
- **The New Year face is named 「小禮物」 ("Little Gift")** and does not mention New Year: before it opens, this name can also be seen in the list for choosing a watch face.

## Changing it yourself

- **Christmas**: change the three files in `watch-app/watchface/looks/xmas/`, then run `python tools/build_watchface.py`. Do not change `src/xmas/res/raw/watchface.xml` directly; that file is assembled, and the tests compare it against the three looks.
- **New Year**: change `watch-app/watchface/src/newyear/res/raw/watchface.xml` directly.
- **Changing the year** (New Year face): add one year to each of `[YEAR] >= 2027`, `[YEAR] < 2028` and `[YEAR] > 2025` in the xml; change the month and day of the two holiday periods in February (search the xml for `[MONTH] == 2`) to those of that year; redraw `ny_2027.png` and `p_txt_year.png`, the two images that have the year on them.
- **Swapping images**: as long as the file name and the aspect ratio stay the same, you can swap them directly. A newly added image has to be used in the xml; the check blocks images that are not used.
- After your changes, run `python tools/build_watchface.py --check` and `python tools/test_build_watchface.py`.

**Not included**: these two xml files were originally written out by a separate generator, and there is also a sample page where the layout can be arranged by dragging on a PC. Both are tied to the author's own image-making process and have not been tidied into a form that other people can use. That is why the xml here has very long lines and is machine-written. When reading it, start from the names of the groups: `lit` is the lit layer, `dim` is the dim version.

## Swapping in your own cats (or dogs)

The cats are not hard-coded in a program. Every cat and every pose is a separate image, and the xml only records "which image goes where, and when it appears". So the least-effort way to swap is to **overwrite directly with the same file name and the same size**, without changing a single character of the xml:

- **New Year face** (`watch-app/watchface/src/newyear/res/drawable-nodpi/`): one set per cat, with file names of the form `ny_cat_<code>_<pose>.png` (240×240, transparent background, the feet flush with the bottom edge of the image). Each pose has three more images that go with it: `…_s.png` (96×96, the small image used for sitting in the back row when it is not that cat's turn to be the lead), `…_rim.png`／`…_rim_s.png` (the bright edge when lit up by fireworks; trace the outline of the original image outward by one ring and you have it), and `ny_cat_<code>_aod.png` (the line drawing for when it is dim; thin lines only, because large bright areas are blocked by the system). Each of the seven codes takes one day as the lead; if you only have three cats, just put the same cat's images into two or three of the codes.
- **Christmas face** (`…/src/xmas/res/drawable-nodpi/`): `cat0.png`–`cat6.png`, `xa_cat_*` and `cot_cat_*` are the cats used by each of the three looks (for which look uses which set, see which ones the three xml files in `looks/xmas/` reference). The `*_blink.png` next to each image is the small patch that covers only the eyes; if you change the cat it has to be redrawn as well, otherwise it will blink with someone else's eyes.
- When the pose is very different (a sitting one swapped for a lying one), the position of the feet will not line up, and you have to go into the xml and change that cat's `x` and `y`. First use `python tools/build_watchface.py --check` to see whether anything references an image that does not exist, then build.
- What we did ourselves was first use an image model to paint the photos in one and the same watercolour style, remove the background, and shrink them to the sizes above. A consistent style matters more than a good likeness: seven different styles placed together look very messy.

Not done yet: the public version does not include a generator that "lays out the positions automatically from a list"; the positions have to be adjusted by hand.
