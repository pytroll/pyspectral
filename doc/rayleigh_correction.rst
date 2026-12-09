Atmospheric correction in the visible spectrum
-----------------------------------------------

.. figure:: _static/truecolor_composite_20170518_nrk_reception_cropped_thumb.png
   :align: left


In particular at the shorter wavelengths around :math:`400-600 nm`, which
include the region used e.g. for ocean color products or true color imagery, in
particular the Rayleigh scattering due to atmospheric molecules or atoms, and
Mie scattering and absorption of aerosols, becomes significant.  As this
atmospheric scattering and absorption is obscuring the retrieval of surface
parameters and since it is strongly dependent on observation geometry, it is
custom to try to correct or subtract this unwanted signal from the data before
performing the geophysical retrieval or generating useful and nice looking
imagery.

In order to correct for this atmospheric effect we have simulated the solar
reflectance under various sun-satellite viewing conditions for a set of
different standard atmospheres, assuming a black surface, using a radiative
transfer model. For a given atmosphere the reflectance is dependent on wavelength,
solar-zenith angle, satellite zenith angle, and the relative sun-satellite
azimuth difference angle:

.. math::

    \sigma = \sigma({\theta}_0, \theta, \phi, \lambda)


The relative sun-satellite azimuth difference angle is defined as illustrated
in the figure below:

.. figure:: _static/sun-satellite-viewing.png
   :alt: Definition of the sun-satellite viewing geometry
   :scale: 70%
   :align: center

The method is described in detail in a `scientific paper`_.

To apply the atmospheric correction for a given satellite sensor band, the
procedure involves the following three steps:

 * Find the effective wavelength of the band
 * Derive the atmospheric absorption and scattering contribution
 * Subtract that from the observations

As the Rayleigh scattering, which is the dominating part we are correcting for
under normal situations (when there is no excessive pollution or aerosols in
the line of sight) is proportional to :math:`\frac{1}{{\lambda}^4}` the
effective wavelength is derived by convolution of the spectral response with
:math:`\frac{1}{{\lambda}^4}`.

To get the atmospheric contribution for an arbitrary band, first the
solar zenith, satellite zenith and the sun-satellite azimuth difference angles
should be loaded.

For the VIIRS M2 band the interface looks like this:

  >>> from pyspectral.rayleigh import Rayleigh
  >>> viirs = Rayleigh('Suomi-NPP', 'viirs')
  >>> import numpy as np
  >>> sunz = np.array([[32., 40.], [31., 41.]])
  >>> satz = np.array([[45., 20.], [46., 21.]])
  >>> ssadiff = np.array([[110, 170], [120, 180]])
  >>> refl_cor_m2 = viirs.get_reflectance(sunz, satz, ssadiff, 'M2')
  >>> print(refl_cor_m2)
  [[ 10.45746088   9.69434733]
   [ 10.35336108   9.74561515]]

This Rayleigh (including Mie scattering and aborption by aerosols) contribution
should then of course be subtracted from the data.
Optionally the red band can be provided as the fifth argument, which will
provide a more gentle scaling in cases of high reflectances (above 20%):

  >>> redband =  np.array([[23., 19.], [24., 18.]])
  >>> refl_cor_m2 = viirs.get_reflectance(sunz, satz, ssadiff, 'M2', redband)
  >>> print(refl_cor_m2)
  [[ 10.06530609   9.69434733]
   [  9.83569303   9.74561515]]

In case you want to bypass the reading of the sensor response functions or you have
a sensor for which there are no RSR data available in PySpectral it is still possible
to derive an atmospheric correction for that band. All that is needed is the effective
wavelength of the band, given in micrometers (:math:`\mu m`). This wavelength is
normally calculated by PySpectral from the RSR data when passing the name of the band
as above.

  >>> from pyspectral.rayleigh import Rayleigh
  >>> viirs = Rayleigh('UFO', 'ufo')
  >>> import numpy as np
  >>> sunz = np.array([[32., 40.], [31., 41.]])
  >>> satz = np.array([[45., 20.], [46., 21.]])
  >>> ssadiff = np.array([[110, 170], [120, 180]])
  >>> refl_cor_m2 = viirs.get_reflectance(sunz, satz, ssadiff, 0.45, redband)
  [[ 9.55453743  9.20336915]
   [ 9.33705413  9.25222498]]

You may choose any name for the platform and sensor as you like, as long as
it does not match a platform/sensor pair for which RSR data exist in PySpectral.

At the moment we have done simulations for a set of standard atmospheres in two
different configurations, one only considering Rayleigh scattering, and one also
accounting for Aerosols. On default we use the simulations with the marine-clean
aerosol distribution and the US-standard atmosphere, but it is possible to specify
if you want another setup, e.g.:

  >>> from pyspectral.rayleigh import Rayleigh
  >>> viirs = Rayleigh('Suomi-NPP', 'viirs', atmosphere='midlatitude summer', rural_aerosol=True)
  >>> refl_cor_m2 = viirs.get_reflectance(sunz, satz, ssadiff, 'M2', redband)
  [[ 10.01281363   9.65488615]
   [  9.78070046   9.70335278]]

At high solar zenith angles the assumptions used in the simulations begin to break
down, which can lead to unrealistic correction values. In particular, for true color
imagery this often results in the red channel being too bright compared to the
green and / or blue channels.
We have implemented an optional scaling method to minimise this overcorrection at
high solar zeniths, `reduce_rayleigh`:

  >>> from pyspectral.rayleigh import Rayleigh
  >>> import numpy as np
  >>> viirs = Rayleigh('Suomi-NPP', 'viirs', atmosphere='midlatitude summer', rural_aerosol=True)
  >>> sunz = np.array([[32., 40.], [80., 88.]])
  >>> satz = np.array([[45., 20.], [46., 21.]])
  >>> ssadiff = np.array([[110, 170], [120, 180]])
  >>> refl_cor_m2 = viirs.get_reflectance(sunz, satz, ssadiff, 0.45, redband)
  [[ 10.40291763 9.654881]
   [ 30.9275331  39.41288558]]
  >>> reduced_refl_cor_m2 = viirs.reduce_rayleigh_highzenith(sunz, refl_cor_m2, 70., 90., 1.)
  [[ 10.40291763 9.654881],
   [ 15.46376655 3.94128856]]

These reduced atmospheric correction (primarily due to increased Rayleigh
scattering in the clear atmosphere) values can then be used to correct the
original satellite reflectance data to produce more visually pleasing imagery,
also at low sun elevations. Due to the nature of this reduction method they
should not be used for any scientific analysis.

Low sun and the terminator: the un-normalised path reflectance
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

What :meth:`~pyspectral.rayleigh.Rayleigh.get_reflectance` returns is the
atmospheric path radiance :math:`L` expressed as a reflectance normalised with
the plane-parallel air mass, that is with the cosine of the sun zenith angle:

.. math::

    \sigma = \frac{\pi L}{E_0 \cos{\theta}_0}

This is what to subtract from observations that were normalised in the same
way. It is however singular at the terminator: the path radiance does not
vanish when the sun reaches the horizon, but the cosine does. Imagery reaching
the terminator is therefore usually normalised with an air mass that stays
finite at the horizon instead (for instance that of Li and Shibata, 2006), and
subtracting a :math:`1/\cos{\theta}_0` normalised path from such data
over-corrects severely.

For this purpose :meth:`~pyspectral.rayleigh.Rayleigh.get_path_reflectance`
returns the path *without* air mass normalisation, in percent:

.. math::

    \sigma_{path} = \frac{\pi L}{E_0} = \sigma \cos{\theta}_0

It is finite and smooth through a sun zenith angle of 90 degrees, and
approaches zero a few degrees beyond. Multiply it with the air mass that the
observations were normalised with before subtracting it. The air mass can also
be passed to the method:

  >>> from pyspectral.rayleigh import Rayleigh
  >>> import numpy as np
  >>> fci = Rayleigh('Meteosat-12', 'fci', aerosol_type='rayleigh_only', atmosphere='us-standard')
  >>> sunz = np.array([85., 89., 90., 91., 95.])
  >>> satz = np.array([40., 40., 40., 40., 40.])
  >>> ssadiff = np.array([90., 90., 90., 90., 90.])
  >>> path = fci.get_path_reflectance(sunz, satz, ssadiff, 'vis_05')
  >>> airmass = my_airmass(sunz)  # the one used to normalise the observations
  >>> refl_cor = fci.get_path_reflectance(sunz, satz, ssadiff, 'vis_05', airmass=airmass)

As for :meth:`~pyspectral.rayleigh.Rayleigh.get_reflectance` the red band can
be given (``redband=``) to relax the correction over bright scenes, and the
result is clipped to the range 0 to 100 percent.

How far this reaches depends on the LUT:

* The default LUTs have zenith *secant* axes, which end at a sun zenith angle of
  87.7 degrees and a satellite zenith angle of 70.5 degrees. Angles beyond are
  clipped to these, so the path reflectance stays at its value at the edge of the
  LUT (and does not go to zero in the night).
* LUTs in the angle format, described below, can go beyond the terminator and
  to large view angles. The expanded ``rayleigh_only`` LUT covers sun zenith
  angles up to 98 degrees and satellite zenith angles up to 89 degrees. Angles
  outside of the LUT's axes are clipped to the range of the axes here too: past
  the last sun zenith angle the path stays at the value of the LUT's last row,
  which is practically zero for a LUT that reaches 98 degrees
  (about :math:`10^{-5}` percent at 550 nm).

Invalid (NaN) angles are treated as zero in both cases, as they always were.

:meth:`~pyspectral.rayleigh.Rayleigh.get_reflectance` works with both formats
and keeps returning a :math:`1/\cos{\theta}_0` normalised path. With a LUT in
the original format its results are unchanged. With a LUT in the angle format
the sun zenith angle is clipped to 88 degrees before the interpolation and the
normalisation, so that the result stays finite; this limit can be changed with
the ``max_sun_zenith`` argument of :class:`~pyspectral.rayleigh.Rayleigh` (it
must be below 90 degrees). Large view angles are used as far as the LUT goes.


The angle format of the LUT files
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The original LUT files hold the :math:`1/\cos{\theta}_0` normalised
reflectance as a function of the *secants* of the zenith angles, on evenly
spaced axes. Neither can describe the terminator: the secant is infinite at 90
degrees and negative beyond. The angle format (``format_version`` 2.0)
therefore stores the un-normalised path on zenith *angle* axes. It is an HDF5
file with these datasets:

====================================  ======================  ==================================================
Dataset                               Shape                   Content
====================================  ======================  ==================================================
``wavelengths``                       (n_wvl,)                Wavelengths in nm, increasing
``sun_zenith_angle``                  (n_sun,)                Sun zenith angles in degrees, strictly increasing,
                                                              the steps need not be even, may exceed 90
``azimuth_difference``                (n_azi,)                Azimuth difference angles in degrees, strictly
                                                              increasing, same convention as the original format
                                                              (the coordinate is 180 degrees minus the
                                                              sun-satellite azimuth difference given to
                                                              ``get_reflectance``)
``satellite_zenith_angle``            (n_sat,)                Satellite zenith angles in degrees, strictly
                                                              increasing, the steps need not be even
``reflectance``                       (n_wvl, n_sun,          Path reflectance :math:`\pi L / E_0` as a fraction
                                      n_azi, n_sat)           (not percent), **not** normalised by any air mass.
                                                              Finite and not negative
====================================  ======================  ==================================================

and these attributes on the file:

``format_version``
    ``"2.0"``
``path_normalization``
    ``"none"``
``source``, ``description``
    Free text on where the data come from and what they are.
``rebuilt_sun_zenith_angles``
    The sun zenith angles of rows that were interpolated from their neighbours
    in the conversion (see below), if any.

The ``reflectance`` dataset carries the ``atmosphere`` attribute and the
``1-axis`` ... ``4-axis`` attributes naming its dimensions. A file is recognised
as being in the angle format by the presence of the ``sun_zenith_angle``
dataset. All datasets have the same floating point type; single precision is
enough.

The path reflectance is interpolated linearly in wavelength, as for the original
format, and then linearly in each of the sun zenith angle, the azimuth difference
and the satellite zenith angle (and no longer in the secants). The values at the
nodes of the LUT are reproduced exactly.

A LUT in the original format is converted with
:func:`pyspectral.rayleigh.convert_lut_to_angle_format`, or with the
``convert_rayleigh_lut.py`` script::

  convert_rayleigh_lut.py -v --angle_decimals 3 rayleigh_lut_us-standard.h5 angle_format/rayleigh_lut_us-standard.h5

The conversion takes the zenith angles as :math:`\arccos(1/\sec)`, which is also
valid for the negative secants that stand for sun zenith angles above 90 degrees,
and the path reflectance as the normalised reflectance divided by the sun zenith
secant. A row whose secant is infinite or larger in magnitude than :math:`10^6`,
that is the row at 90 degrees, can not be converted like this: it is rebuilt by
linear interpolation in sun zenith angle between the neighbouring rows, which is
logged and recorded in the ``rebuilt_sun_zenith_angles`` attribute. Negative path
reflectances are set to zero. ``--angle_decimals`` rounds away the noise in
angles that were stored as single precision secants (4.99999 instead of 5 degrees).

.. note::

    The conversion keeps the nodes of the LUT, and on these the converted LUT
    gives the same results as the original. Between the nodes it does not,
    since the interpolation is then linear in angle instead of in secant. This
    matters for the original LUTs, whose evenly spaced secants are far apart in
    angle at high sun (the first step is from 0 to 36.9 degrees): converted
    as they are, their results between the nodes change by up to about 20 percent
    (4 percent RMS). The angle format is meant for LUTs computed on a dense
    angle grid, like the expanded ``rayleigh_only`` LUT (5 degree steps at high
    sun, 1 degree steps towards the horizon).

To use a LUT in the angle format, either give the file to the
:class:`~pyspectral.rayleigh.Rayleigh` class:

  >>> fci = Rayleigh('Meteosat-12', 'fci', lut_filename='/path/to/rayleigh_lut_us-standard.h5')

or configure it in the ``pyspectral.yaml`` file, for an aerosol type and an
atmosphere:

.. code-block:: yaml

    rayleigh_lut_files:
      rayleigh_only:
        us-standard: /path/to/rayleigh_lut_us-standard.h5

No download and no version check is done for such files. For the LUTs that
PySpectral downloads, the version to use can be selected per aerosol type, and
version 2.0.0 of the ``rayleigh_only`` LUTs is the one in the angle format:

.. code-block:: yaml

    rayleigh_lut_versions:
      rayleigh_only: v2.0.0
    # needed as long as that version is not published on zenodo:
    rayleigh_lut_urls:
      rayleigh_only: https://www.example.com/pyspectral_atm_correction_luts_no_aerosol.tgz

Version 2.0.0 is not the default and not published at the time of writing, so
without the ``rayleigh_lut_urls`` option (or a mirror providing
``luts/v2.0.0/pyspectral_atm_correction_luts_no_aerosol.tgz``) selecting it
leads to an error message and no download. The tarball is expected to hold the
``rayleigh_lut_<atmosphere>.h5`` files and a ``PYSPECTRAL_ATM_CORR_LUT_RO``
file containing ``v2.0.0``. The other aerosol types are not affected by these
options.

.. _Satpy: http://www.github.com/pytroll/satpy
.. _zenodo: https://doi.org/10.5281/zenodo.1288441
.. _`scientific paper`: https://doi.org/10.3390/rs10040560
