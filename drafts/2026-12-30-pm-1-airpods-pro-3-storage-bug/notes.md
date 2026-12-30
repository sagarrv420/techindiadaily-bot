**Story Title:** Faulty AirPods Pro 3 Firmware Bug Fills iPhone Storage With Duplicate Downloads

**Product Type:** Wireless Earbuds (AirPods Pro 3)

**Concrete Facts:**
1. **The Bug:** A firmware catalog bug affecting AirPods Pro 3 wireless earbuds causes connected iPhones to continuously download duplicate update files that fail to install, filling up phone storage with hundreds of megabytes to multiple gigabytes of data.
2. **Discovery:** Apple user Steven Chang identified the issue on the Apple Developer forums last week, noting the bug stems from Apple's update catalog incorrectly advertising firmware updates (such as version 91.x instead of 9.1.47.0, or re-pushing the 9B47 firmware released last month).
3. **File Size:** Each unpacked copy of the firmware download is approximately 18MB, but because iOS cleanup pauses while the AirPods Pro 3 are connected, files accumulate faster than they are deleted.
4. **Developer Test Results:** On an iPhone restored to iOS 27.3.1 (build 24C101), a developer recorded 1,073 MB of disk writes within 45 minutes of setup, accumulating 42 duplicate copies in 3 hours.
5. **Reddit User Test Results:** Reddit user u/Familiar_Jaguar4489 reported losing 3.44GB of iPhone storage space in 11 minutes during one test, and 2.79GB within an hour during another test.
6. **Beta Test Reproduction:** MacRumors reproduced the issue on the iOS 27.4 beta, observing an immediate 300MB drop in available iPhone storage after reconnecting the earbuds once.
7. **Workaround Data:** Disabling Bluetooth stopped the cycle for one user, allowing their iPhone's System Data to gradually clear from 48.6 GB down to around 34 GB as iOS pruned the files.

**India Angle:**
India price/launch: not announced

Source: https://www.androidauthority.com/airpods-update-bug-3750787/
Source: https://9to5mac.com/2026/12/29/airpods-pro-3-storage-bug-iphone/