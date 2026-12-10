"""Published nominal interfaces only; catalog data is not a stand-in for a modeled SKU."""
from sketch import Q

SOURCE={'manufacturer':'HIWIN','document':'Linear Guideway Catalog G99TE24-2410','page':88,'table':'2-4-19',
        'url':'https://s3.amazonaws.com/www.motionusa.com/hiwin/2025/Linear-Guideway-Catalog-2025.pdf#page=91'}


def guide_interfaces():
    common={'widthMm':27,'assemblyHeightFromRailBaseMm':13,'mountingPitchAcrossMm':20,'mountingThread':'M3',
            'mountingThreadDepthMm':Q('3.5'),'railWidthMm':12,'railHeightMm':8,'railHolePitchMm':25,
            'railClearanceHoleDiameterMm':Q('3.5'),'railCounterboreDiameterMm':6,'railCounterboreDepthMm':Q('4.5')}
    return [{'seriesModel':model,'availability':'interface_data_only','source':SOURCE,**common,
             'blockLengthMm':Q(length),'mountingPitchAlongMm':pitch} for model,length,pitch in (('MGN12C','34.7',15),('MGN12H','45.4',20))]
