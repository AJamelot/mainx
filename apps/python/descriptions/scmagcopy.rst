scmagcopy is a |scname| module which copies a
:ref:`api-python-datamodel-magnitude` of a specific type, e.g., M(USGS), to an
:ref:`api-python-datamodel-origin` that has been associated to an
:ref:`api-python-datamodel-event`.

Processing steps performed:

#. By default listen only for new origins associated to an event
   (:ref:`api-python-datamodel-originreference`). Unless the configuration parameter
   updatePreferredOrigin is enabled then the module will listen as well to any Event update
   about its preferred Origin.
#. Check if the referenced origin (or new preferred Origin if enabled) already contains any
   magnitude of the configured type and stop here if this is the case.
#. Iterate through all origins and magnitudes of the corresponding event to search for any
   available magnitude of the configured type to copy.
#. Copy the latest magnitude of the configured type  to the new origin referenced  
   just received. If user disabled the configuration parameter keepTimeline, it allows to 
   copy latest magnitude into origin created before the magnitude published. Useful in case of 
   a late manual review and a change of the  preferred Origin.
#. Send the magnitude copy to the messaging system.
#. Let :ref:`scevent` decide whether the new magnitude becomes preferred.
