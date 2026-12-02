# Colour profiles

The script converts to CMYK using **Coated FOGRA39** (the standard for coated
paper in the UK/EU, and what MOO prints to).

You usually don't need to put anything here: anyone with Adobe Creative Cloud
already has `CoatedFOGRA39.icc`, and the script finds it automatically.

If you don't have Adobe CC, download **ISO Coated v2 (ECI)**, which is the
same FOGRA39 standard:

1. Go to https://www.eci.org → Downloads → ICC profiles → `eci_offset_2009.zip`
2. Unzip it and copy `ISOcoated_v2_eci.icc` into this `profiles` folder.

Any `.icc` file in this folder is used before the Adobe one, so only keep the
one you want here.
