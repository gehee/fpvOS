/* SPDX-License-Identifier: GPL-2.0-only */
/* OS04J10 gain ladders and encodings.
 *
 * The AE's index space is the Q10 pair below, the same ladders ml-aed uses
 * (its gains.h, recovered from the P1 sensor control interface): index 0 is
 * 1x (1024), the analogue ladder reaches about 114.7x at 219 and the digital
 * one about 15.75x at 127. They are not this sensor's own calibration; they
 * are the indices the AE sends, so the driver converts through them.
 *
 * The vendor library's AE commit writes five page-1 registers with every
 * exposure update: 0x24 alone and the 0x1f/0x20 and 0x14/0x15 pairs. The
 * bring-up table's page-1 block anchors the formats: 0x1f/0x20 = 0x0040 is
 * 1x in Q6 and 0x24 = 0x10 is 1x in Q4; 0x14 is left at its power-on default
 * beside 0x15 = 0x08, consistent with a Q8 pair at about 1x. Which register
 * carries which stage the bench decides; the driver's gain_mode mask selects
 * what the controls write, and each shift below converts the Q10 index gain
 * into the register's own format.
 */
#ifndef OS04J10_GAIN_H
#define OS04J10_GAIN_H

/* The analogue ladder, Q10: 1024 is 1x, 117452 about 114.7x. */
static const unsigned int os04j10_analogue_lut[] = {
	 1024, 1055, 1088, 1120, 1152, 1183, 1216, 1248, 1280, 1311, 1344, 1376,
	 1408, 1439, 1472, 1504, 1536, 1567, 1600, 1632, 1664, 1695, 1728, 1760,
	 1792, 1823, 1856, 1888, 1920, 1951, 1984, 2016, 2048, 2112, 2176, 2240,
	 2304, 2368, 2432, 2496, 2560, 2624, 2688, 2752, 2816, 2880, 2944, 3008,
	 3072, 3136, 3200, 3264, 3328, 3392, 3456, 3520, 3584, 3648, 3712, 3776,
	 3788, 3907, 4025, 4144, 4262, 4380, 4499, 4617, 4736, 4854, 4972, 5091,
	 5210, 5327, 5446, 5564, 5683, 5801, 5919, 6038, 6157, 6275, 6393, 6511,
	 6630, 6749, 6866, 6985, 7104, 7222, 7341, 7458, 7577, 7814, 8051, 8288,
	 8524, 8761, 8998, 9235, 9472, 9708, 9946, 10182, 10419, 10655, 10893, 11129,
	 11366, 11602, 11840, 12077, 12313, 12550, 12787, 13024, 13260, 13497, 13734,
	 13971, 14208, 14444, 14682, 14918, 15155, 15629, 16102, 16576, 17049, 17523,
	 17996, 18470, 18944, 19418, 19891, 20365, 20838, 21312, 21785, 22259, 22732,
	 23206, 23680, 24154, 24627, 25101, 25574, 26048, 26521, 26995, 27468, 27942,
	 28416, 28890, 29363, 29837, 30310, 31257, 32204, 33152, 34099, 35046, 35993,
	 36940, 37888, 38835, 39782, 40729, 41676, 42624, 43571, 44518, 45465, 46412,
	 47360, 48307, 49254, 50201, 51148, 52096, 53043, 53990, 54937, 55884, 56832,
	 57779, 58726, 59673, 60620, 62515, 64409, 66304, 68198, 70092, 71987, 73881,
	 75776, 77670, 79564, 81459, 83353, 85248, 87142, 89036, 90931, 92825, 94720,
	 96614, 98508, 100403, 102297, 104192, 106086, 107980, 109875, 111769,
	 113664, 115558, 117452, 119347
};

/* The digital ladder, Q10: 1024 is 1x, 16128 about 15.75x. */
static const unsigned int os04j10_digital_lut[] = {
	 1024, 1055, 1088, 1120, 1152, 1183, 1216, 1248, 1280, 1311, 1344, 1376,
	 1408, 1439, 1472, 1504, 1536, 1567, 1600, 1632, 1664, 1695, 1728, 1760,
	 1792, 1823, 1856, 1888, 1920, 1951, 1984, 2016, 2048, 2112, 2176, 2240,
	 2304, 2368, 2432, 2496, 2560, 2624, 2688, 2752, 2816, 2880, 2944, 3008,
	 3072, 3136, 3200, 3264, 3328, 3392, 3456, 3520, 3584, 3648, 3712, 3776,
	 3840, 3904, 3968, 4032, 4096, 4224, 4352, 4480, 4608, 4736, 4864, 4992,
	 5120, 5248, 5376, 5504, 5632, 5760, 5888, 6016, 6144, 6272, 6400, 6528,
	 6656, 6784, 6912, 7040, 7168, 7296, 7424, 7552, 7680, 7808, 7936, 8064,
	 8192, 8448, 8704, 8960, 9216, 9472, 9728, 9984, 10240, 10496, 10752, 11008,
	 11264, 11520, 11776, 12032, 12288, 12544, 12800, 13056, 13312, 13568, 13824,
	 14080, 14336, 14592, 14848, 15104, 15360, 15616, 15872, 16128
};

/* The ladder's gain at an AE index, Q10, the index clamped to the ladder. */
static inline unsigned int os04j10_gain_q10(unsigned int index, bool analogue)
{
	const unsigned int *lut = analogue ? os04j10_analogue_lut
					   : os04j10_digital_lut;
	unsigned int n = analogue ? ARRAY_SIZE(os04j10_analogue_lut)
				  : ARRAY_SIZE(os04j10_digital_lut);

	if (index >= n)
		index = n - 1;
	return lut[index];
}

#endif
