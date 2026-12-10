# IS593 final presentation: speaker notes

Spoken script for each slide, in deck order (from the notes of the Slides artifact).

## 1. Screens that talk to your glasses

Good afternoon. Imagine you wear smart glasses in front of a screen: a TV, an ad panel, a museum display. We show that this screen can send a message to your glasses through light alone, with no camera, no microphone, and no permission. Whether that is a feature or a privacy problem depends on who controls the screen.

## 2. A screen can send an ID to the glasses in front of it

Here is the idea in four steps. Any screen or light source changes its overall brightness by about three percent, slowly, around one change per second. That is too small and too slow for you to notice. But every phone and every pair of smart glasses has an ambient light sensor, the one used for auto-brightness, and it sees this ripple. From the ripple we decode a message: an ID that says what you are looking at, where, and when.

## 3. Glasses that film are being banned

Why now? Today, glasses that want to know what you look at film it, and cameras on glasses are becoming a problem. In October, 35 museums, clubs and festivals in Groningen banned them. The European data protection board asked that glasses clearly signal when they record. Courts, pools and cinemas ban them too, and in 2024 students showed you can identify strangers in real time with Ray-Ban Meta. Filming raises copyright, image rights and bystander privacy.

## 4. A painting can identify itself to your glasses

Light gives us another way. In a museum, the spotlight above each painting carries the artwork's ID as a tiny brightness ripple. Your glasses read it with the light sensor and open the right audio guide, a translation, or accessibility content. Nothing is filmed, so there is no copyright issue with the artwork, and no other visitor ends up in a recording. This works exactly where camera glasses are being banned.

## 5. The film tells the glasses which scene is playing

Same thing at home or in a cinema, and here our system gives two tools. First, the broadcaster can hide the programme's ID in the film's light, exactly like the museum lamp. Second, even without a beacon, the film's own light changes are a fingerprint: our decoder matches the sensor trace against the film, and it found the right position within half a second in 98 out of 100 recordings. With that, glasses can show subtitles in your language, in sync, or audio description, with no microphone and no camera, so it also works in a cinema that bans camera glasses.

## 6. The same channel works without consent

So far, these were nice features. Now flip it. It is the same channel, but nobody asked for your consent. And the question becomes: who else controls a screen you stand in front of every day?

## 7. Ad panels can learn your daily route

Advertisers. Here is one person's Monday. At 8:02 the bus stop in Belleville, at 8:41 metro line 2 at Étoile, at 6:30 Les Halles. Each ad panel hides its own ID in the light: 17, 42, 93. An app running on the glasses, any app with an ad SDK, reads the light sensor in the background, with no permission, decodes the IDs and uploads them with a timestamp. The ad network knows where each panel is, so it rebuilds this person's route: home stop, commute, shopping, every weekday, and can link the glasses to the household TV. No camera, no microphone, nothing visible.

## 8. What the ad network sees: one device, one Monday

This is what the ad network gets back. It knows where each panel is, so three IDs and three timestamps become a route on a map of Paris: the bus stop in Belleville at 8:02, metro line 2 at Étoile at 8:41, Les Halles at 6:30 in the evening. After a few weekdays it can guess home, work and shopping habits for this device, and link it to the household TV that shows the same kind of beacon. The person never gave a permission, and nothing was visible.

## 9. Sound got a permission, light did not

This is not science fiction: it already happened with sound. In 2016, SilverPush hid inaudible ultrasonic beacons in TV ads to track viewers across devices, and the FTC sent warning letters to 12 app developers. Since then, the microphone needs a permission and shows an indicator. Our work is the same attack with light. And today, the light sensor is still open to every app, with no rule and no warning.

## 10. The full pipeline

Here is the whole pipeline. The advertiser starts from an 8-bit ID, 228. It becomes a beacon: a slow brightness ripple of about 3 percent. Every pixel of the ad is multiplied by one plus that ripple, so it plays on any screen. On the other side, any app on the glasses reads the light sensor, with no permission. This is a real trace from our phone: you mostly see the film, the beacon is hidden inside. The app uploads it, and the ad server, which knows the film, removes the film's own light, fits each slot and reads 228 back, with a checksum.

## 11. 4-FSK changes the tone, PN-BPSK flips a code

We compared two ways to write the ID into the light. With 4-FSK, each 10-second slot is a sine at one of four frequencies, so it carries 2 bits; the receiver measures the energy at the four tones and keeps the strongest. With PN-BPSK, each bit is a 15-chip pseudo-random code, sent as is for a 1 or inverted for a 0; the receiver correlates with the code and reads the sign. The code spreads the bit over a wide band, so it resists slow drifts on dark, still scenes; the tones resist the sharp jumps of fast cuts.

## 12. The whole channel on one page

For those who want the details, here is the whole channel. We scale every pixel by one plus a, times an envelope b, times the symbol waveform s, in linear light. The envelope boosts the beacon on dark scenes up to 12 percent, and the frame starts on the brightest stretch. The receiver no longer needs the LOCK tone: it finds the frame by correlating the sensor trace with the film it knows. Then either four FSK tones between 1.1 and 2.3 hertz, or a 15-chip PN code. On our 100 adaptive trials FSK edges it, 37 against 34 out of 50: FSK is better on fast cuts, PN on dark and still scenes, so the waveform could be chosen per content. The sensor samples at 5.56 hertz in whole lux. The decoder subtracts the predicted film, divides by the envelope, and picks the strongest tone in each slot.

## 13. What we built after the project update

What did we actually build since the project update? On December 1, the content-aware decoder: it predicts the film’s light from its frames and finds where the frame starts by correlation, so we no longer need the LOCK tone. On December 5 we tried a measured baseline, a recording of the film without the beacon; it helps only at 5 cm and does not survive a change of distance, so we dropped it. On December 6, five real films and batch campaigns that run everything at 35 then 55 cm, and a faster frame, 63 instead of 113 seconds. And on December 7, the adaptive beacon. At the update we had a gray test video, a blind decoder and 53 recordings.

## 14. 3 % decodes at 55 cm: a TV at 2.6 m, an ad screen at 10 m

How far does it reach? On gray video, a 3 percent beacon decodes at 55 centimetres from our 14-inch laptop. What matters to the sensor is the share of the screen's light it receives, and that depends on screen size and distance. On the right, that share for three screens, from 1 centimetre to 1 kilometre. Up close you get almost all of the light; past a distance set by the screen size it drops and then settles towards zero, falling with the square of the distance. The share we have at 55 centimetres, about 5 percent, is what you get 2.6 metres from a 65-inch TV, a normal sofa distance, or 10 metres from a 6 by 3 metre ad screen at a bus stop.

## 15. Knowing the film: 0/20 → 17/20 on a real film

Here is the key method. A blind decoder band-passes the sensor trace and fits the tones in each slot. On a film, scene changes move the light by 5 to 11 percent, more than our 3 percent beacon and in the same band, so it gets 0 IDs out of 20. Our content-aware decoder uses what the advertiser knows: the video. From the frames it predicts how the screen's light changes, fits that prediction to the sensor trace, subtracts it, and only then fits the slots. That gives 17 out of 20. A checksum rejects wrong IDs.

## 16. Below about 50 lux, a 3 % beacon is lost

The second problem is darkness. On five films, the bright clips, at 70 and 97 lux on the sensor, decode every time. The dark ones, below 30 lux, almost never. The sensor only reports whole lux, so at 25 lux a 3 percent ripple is smaller than one step: it simply disappears. The line sits around 50 lux. Ads and TV menus are mostly bright; cinema is mostly dark.

## 17. Loop the ID, help the dark shots

How does the adaptive beacon work? In a real deployment the ID repeats in a loop, because the glasses arrive at any moment: a visitor in the museum, a viewer who turns on their glasses mid-film, someone waiting at a bus stop. The problem is that a film has bright shots and dark shots, and on a dark shot a 3 percent change is less than one lux at the sensor. So the advertiser, who knows the film, sets the gain shot by shot: 3 percent times 0.3 divided by the film brightness, kept between 3 and 12 percent. 0.3 is the brightness where a fixed 3 percent already decoded, about 50 lux. Here, the bright shots at 60 and 145 seconds stay at 3 percent; the dark shot at 76 seconds goes to 5 percent, and the very dark one at 20 seconds to 11 percent. In our tests we sent one frame per recording, starting on the brightest minute, shaded here. The next step is to skip the dark shots instead of boosting them, which stays invisible; we have not tested that yet.

## 18. The adaptive beacon decodes on all five films

So the beacon adapts to the content: it starts on the brightest stretch of the film, and boosts the amplitude up to 12 percent on dark scenes, which the decoder divides back out. The fixed beacon, in grey, only works on the bright clip: 7 out of 30. The adaptive one, in blue, decodes on every film: 70 out of 100, 40 out of 50 at 35 cm and 30 out of 50 at 55 cm. The darkest film, Tears of Steel, stays hard: 6 out of 20.

## 19. No waveform wins everywhere: pick it per content

Which waveform is better? Neither, overall: 37 out of 50 for FSK, 34 for PN. But they fail on different films. FSK tones survive fast scene changes: 9 out of 10 on the fast-cut clip, against 2 for PN. The PN code holds better on dark and still scenes: 10 against 6 on Sintel, 4 against 2 on Tears of Steel. Since the advertiser knows the film, it can simply choose the waveform per clip. We have not tested that combination yet.

## 20. One ID now takes 63 s instead of 113 s

Speed. In November one ID took 113 seconds; with faster tones and shorter slots it now takes 63, nearly twice as fast. A very fast scheme with 5-second slots failed: scene changes do not average out that fast. With the noise we measured, picking the best of 256 codewords should bring one ID to about 16 seconds. That is a calculation, not yet built. Today it fits someone who stays a minute in front of a bright screen.

## 21. Three OS changes would close the channel

How do we close it? Three OS changes. Round the readings apps get, for example to 50 lux like the W3C web API; our beacon moves the reading by only 1 to 3 lux. Smooth background readings below 0.2 hertz; our signal lives between 1 and 2.5. Or ask for a permission for continuous background light sensing, like the microphone. These effects are estimates; next we replay our recorded traces through each filter.

## 22. What we could explore next

Where would we go next? Six directions. First, recognise the film among many: a library of light fingerprints, so the glasses know which film and then where in it, which is what TV and cinema need. Second, choose the waveform per film, since FSK and PN fail on different content. Third, modulate by region instead of the whole frame, putting the beacon on bright patches. Fourth, much faster IDs with codebook decoding and error correction, about 16 seconds in theory. Fifth, real smart glasses in front of a real bus-stop panel. And finally, a perception test to know what people actually notice.

## 23. What we have not shown yet

For the questions, here is what we have not shown yet. Visibility: nobody has watched the 12 percent boost in a perception test. Hardware: one phone and one laptop, no real smart glasses. Room lighting: in some rooms the lamp flickers below 5 hertz, right on our tones; our dorm LED lamp showed up at about 0.5 and 1.4 hertz. It is steady, so it can be measured and probably removed, but we have not tested that. Range on films: measured up to 55 cm, farther is a model. Speed: 16 seconds is a calculation. And statistics: 3 to 10 trials per point, so error bars are wide.

## 24. A brightness change nobody sees is enough to identify a screen

To conclude: a brightness change nobody sees is enough for a screen to identify itself to the glasses in front of it. With consent, that is useful: a museum spotlight that names the painting without a camera, a TV or a cinema that gives you subtitles or audio description in sync. Without consent, it is tracking: ad panels that rebuild your daily route. On five real films we decode 70 IDs out of 100, knowing the film takes us from 0 to 17 out of 20, and one ID takes 63 seconds. Light sensors should need a permission. Thank you.

## 25. refs

References for the prior work on light sensors, the ultrasonic beacon precedent, and the recent news on smart-glasses bans.
