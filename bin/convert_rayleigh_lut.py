"""Convert an atmospheric correction Look-Up Table to the angle format.

Script to convert a LUT with zenith secant axes and a path reflectance
normalised by the cosine of the sun zenith angle to the format with zenith
angle axes and an un-normalised path reflectance, which can reach beyond the
terminator. See :func:`pyspectral.rayleigh.convert_lut_to_angle_format`.

"""

import argparse
import logging

from pyspectral.rayleigh import convert_lut_to_angle_format
from pyspectral.utils import logging_off, logging_on

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description='Convert an atm correction LUT file from secant axes to zenith angle axes')
    parser.add_argument("secant_lut", help="The LUT file to convert", type=str)
    parser.add_argument("angle_lut", help="The LUT file to create", type=str)
    parser.add_argument("--angle_decimals", "-a", type=int, default=None,
                        help="Number of decimals to round the zenith angles to (default: no rounding)")
    parser.add_argument("--max_abs_secant", "-m", type=float, default=1.e6,
                        help="Rows with a larger sun zenith secant are rebuilt from their neighbours (default: 1e6)")
    parser.add_argument("-v", '--verbose', help="Turn logging on", action='store_true')

    args = parser.parse_args()
    if args.verbose:
        logging_on(logging.INFO)
    else:
        logging_off()

    convert_lut_to_angle_format(args.secant_lut, args.angle_lut,
                                max_abs_secant=args.max_abs_secant, angle_decimals=args.angle_decimals)
