#!/usr/bin/env seiscomp-python
# -*- coding: utf-8 -*-
"""
scmagcopy - SeisComP module copying magnitudes to new origin references.

Processing steps performed:

 1. By default listen only for new origins associated to an event (OriginReference).
    If updatePreferredOrigin is enabled, listen also to any event update about
    the preferred origin.
 2. Check if the referenced origin (or new preferred origin if enabled) already 
    contains any magnitude of the configured type and stop here if this is the case.
 3. Iterate through all origins and magnitudes of the corresponding event.
 4. Copy the latest magnitude of the configured type to the origin referenced by
    the new origin reference just received. By default always copy magnitude created
    before the origin creation time unless user disabled keepTimeline.
 5. Send the magnitude copy to the messaging system.
 6. Let scevent decide whether the new magnitude becomes preferred.

Usage: scmagcopy [OPTIONS]
"""

import sys

from seiscomp import client, core, datamodel, logging


class MagnitudeCopy(client.Application):
    def __init__(self, argc, argv):
        super().__init__(argc, argv)
        self.setMessagingEnabled(True)
        self.setDatabaseEnabled(True, True)
        self.addMessagingSubscription("EVENT")
        self.addMessagingSubscription("LOCATION")
        self.addMessagingSubscription("MAGNITUDE")
        self.setPrimaryMessagingGroup("MAGNITUDE")
        self.magAuthorsAllowed = []
        self.magAuthorsDenied = []
        self.orgAuthorsAllowed = []
        self.orgAuthorsDenied = []
        self.orgMethodsAllowed = []
        self.orgMethodsDenied = []
        self.magType = ["M(USGS)"]
        self.updatePreferredOrigin = False
        self.keepTimeline = True

    def createCommandLineDescription(self):
        super().createCommandLineDescription()

        self.commandline().addStringOption(
            "Processing",
            "mag-type",
            f"Magnitude type to copy if present, default: {self.magType}.",
        )

    def validateParameters(self) -> bool:
        if not super().validateParameters():
            return False

        try:
            self.magType = self.commandline().optionStrings("mag-type")
        except Exception:
            pass

        return True

    def initConfiguration(self):
        if not client.Application.initConfiguration(self):
            return False

        try:
            self.magType = self.configGetStrings("magType")
        except Exception:
            pass
        try:
            self.updatePreferredOrigin = self.configGetBool("updatePreferredOrigin")
        except Exception:
            pass
        try:
            self.keepTimeline = self.configGetBool("keepTimeline")
        except Exception:
            pass
        try:
            self.magAuthorsAllowed = self.configGetStrings("magnitudeAuthor.allowed")
        except Exception:
            pass
        try:
            self.magAuthorsDenied = self.configGetStrings("magnitudeAuthor.denied")
        except Exception:
            pass
        try:
            self.orgAuthorsAllowed = self.configGetStrings("originAuthor.allowed")
        except Exception:
            pass
        try:
            self.orgAuthorsDenied = self.configGetStrings("originAuthor.denied")
        except Exception:
            pass
        try:
            self.orgMethodsAllowed = self.configGetStrings("originMethod.allowed")
        except Exception:
            pass
        try:
            self.orgMethodsDenied = self.configGetStrings("originMethod.denied")
        except Exception:
            pass
        return True

    def printUsage(self):
        # Module specific information
        print(__doc__)

        # Parameters inherited from base class
        super().printUsage()

    @staticmethod
    def createdAfter(o1, o2):
        # Return True if o2 created after o1
        try:
            creationTime1 = o1.creationInfo().creationTime()
        except ValueError:
            creationTime1 = None

        try:
            creationTime2 = o2.creationInfo().creationTime()
        except ValueError:
            creationTime2 = None

        return creationTime2 and (not creationTime1 or creationTime2 > creationTime1)

    @staticmethod
    def formatMag(mag):
        return f"{mag.type()} {mag.magnitude().value()} ({mag.publicID()})"

    @staticmethod
    def ellipsisJoin(s1, s2, len_max):
        len_s1 = len(s1)
        len_remain = len_max - len_s1

        # first and second string fit into len_max
        if len_remain >= len(s2):
            return s1 + s2

        ellipsis = "..."
        len_ellipsis = len(ellipsis)

        # no space for ellipsis: truncate first string at the back
        if len_max <= len_ellipsis:
            return s1[:len_max]

        # first string exceeds max len: truncate first string at the front and
        # append ellipsis
        if len_remain <= len_ellipsis:
            return s1[: (len_max - len_ellipsis)] + ellipsis

        # trunctate second string at the front
        len_remain -= len_ellipsis
        return s1 + ellipsis + s2[-len_remain:]

    def copyMagnitude(self, magnitude, origin):
        # collect notifier
        wasEnabled = datamodel.Notifier.IsEnabled()
        datamodel.Notifier.SetEnabled(True)

        now = core.Time.UTC()

        # clone magnitude and generate new public ID
        magCopy = datamodel.Magnitude.Cast(magnitude.clone())
        datamodel.PublicObject.GenerateId(magCopy)

        # generate creation info referencing original magnitude
        ci = datamodel.CreationInfo()
        ci.setAgencyID(self.agencyID())
        ci.setAuthor(self.author())
        ci.setCreationTime(now)
        ci.setVersion(self.ellipsisJoin("clone of ", magnitude.publicID(), 64))
        magCopy.setCreationInfo(ci)

        # add magnitude to origin
        origin.add(magCopy)

        # send notifier
        msg = datamodel.Notifier.GetMessage()
        datamodel.Notifier.SetEnabled(wasEnabled)
        self.connection().send(msg)

        logging.info(
            f"Added magnitude {self.formatMag(magCopy)} as copy of "
            f"{magnitude.publicID()} to origin {origin.publicID()}"
        )

    def loadOriginWithMagnitudes(self, originID):
        origin = self.query().getObject(datamodel.Origin.TypeInfo(), originID)
        origin = datamodel.Origin.Cast(origin)
        if not origin:
            raise ValueError(f"Could not load origin {originID}")

        # load magnitudes of origin
        magCount = self.query().loadMagnitudes(origin)
        logging.debug(f"Loaded {magCount} magnitude(s) of {originID}")

        return origin

    def checkAuthors(self, obj, allowed, denied):
        # Check if obj has an author name allowed
        # and denied.
        # Return true if allowed false if denied
        objID = obj.publicID()
        objType = obj.className()
        check = False

        if len(allowed) > 0:
            for author in allowed:
                if author in obj.creationInfo().author():
                    logging.debug(
                        f"Author name '{obj.creationInfo().author()}' is allowed."
                        f"{objType} {objID} eligible for copy."
                    )
                    check = True
                    break
            if not check:
                logging.debug(
                    f"Author name '{obj.creationInfo().author()}' not allowed. "
                    f"{objType} {objID} ignored for copy."
                )
        else:
            # All new origins regardless author name
            # can recieve a copy of the selected magnitude
            check = True

        # Check denied author list for copy
        if obj.creationInfo().author() in denied:
            logging.debug(
                f"Author name '{obj.creationInfo().author()}' is denied. "
                f"{objType} {objID} ignored for copy."
            )
            check = False

        return check

    def checkMethods(self, obj, allowed, denied):
        # Check if obj has an author name allowed
        # and denied.
        # Return true if allowed false if denied
        objID = obj.publicID()
        objType = obj.className()
        check = False
        if len(allowed) > 0:
            for method in allowed:
                if method in obj.methodID():
                    logging.debug(
                        f"MethodID '{obj.methodID()}' is allowed."
                        f"{objType} {objID} eligible for copy."
                    )
                    check = True
                    break
            if not check:
                logging.debug(
                    f"MethodID '{obj.methodID()}' not allowed."
                    f"{objType} {objID} ignored for copy."
                )
        else:
            # All new origins regardless methodID name
            # can recieve a copy of the selected magnitude
            check = True

        # Check denied author list for copy
        if obj.methodID() in denied:
            logging.debug(
                f"{objID} from method '{obj.methodID()}' "
                f"is disabled to get a copy of any magnitude"
                f"{self.magType}"
            )
            check = False

        return check

    def processOriginReference(self, eventID, originReference):
        # load origin for reference
        originID = originReference.originID()
        logging.info(f"Processing origin reference {originID} of event {eventID}")
        origin = self.loadOriginWithMagnitudes(originID)

        # check if origin already contains magnitude of desired type
        priorityIdx = None
        for iMag in range(origin.magnitudeCount()):
            mag = origin.magnitude(iMag)
            if mag.type() in self.magType:
                priorityIdx = self.magType.index(mag.type()) + 1
                logging.info(
                    f"Origin {originID} already contains desired magnitude of type "
                    f"{mag.type()} with priority {priorityIdx}/{len(self.magType)} "
                    f"from {self.magType}."
                )
                return

        if priorityIdx is None:
            logging.debug(
                f"{originID} does not contain any magnitude of type {self.magType}"
            )

        # check if new origin is filtered out from author lists
        if not self.checkAuthors(origin, self.orgAuthorsAllowed, self.orgAuthorsDenied):
            return

        # check if new origin is filtered out from method lists
        if not self.checkMethods(origin, self.orgMethodsAllowed, self.orgMethodsDenied):
            return

        # load event
        event = self.query().getObject(datamodel.Event.TypeInfo(), eventID)
        event = datamodel.Event.Cast(event)
        if not event:
            raise ValueError(f"Could not load event {eventID}")

        orefCount = self.query().loadOriginReferences(event)
        logging.debug(
            f"Searching magnitude of type {self.magType} in {orefCount} origins of "
            f"event {eventID}"
        )

        # Search for latest magnitude of given type in all referenced origins. Store
        # pointer to origin containing latest magnitude to prevent NPE in clone()
        # of copyMagnitude.
        latestMag = None
        latestMagOrigin = None
        latestMagIndex = len(self.magType)

        for iOriginRef in range(orefCount):
            templateOriginID = event.originReference(iOriginRef).originID()
            if templateOriginID == originID:
                continue
            try:
                templateOrigin = self.loadOriginWithMagnitudes(templateOriginID)
            except ValueError as e:
                logging.warning(e)
                continue
            if self.keepTimeline:
                # Return True if templateOrigin created after origin
                if self.createdAfter(origin, templateOrigin):
                    logging.debug(
                        f"{templateOriginID} ignored because "
                        f"Origin created after current origin {originID}."
                    )
                    continue

            for iMag in range(templateOrigin.magnitudeCount()):
                mag = templateOrigin.magnitude(iMag)

                # Check magnitude authors filters
                if not self.checkAuthors(
                    mag, self.magAuthorsAllowed, self.magAuthorsDenied
                ):
                    continue

                if mag.type() in self.magType and (
                    not latestMag or self.createdAfter(latestMag, mag)
                ):
                    magIndex = self.magType.index(mag.type()) + 1

                    if self.keepTimeline:
                        if self.createdAfter(origin, mag):
                            # Return True if mag created after origin
                            logging.debug(
                                f"{self.formatMag(mag)} ignored because created "
                                f"after current origin {originID}."
                            )
                            continue

                    if latestMag:
                        logging.debug(
                            f"Found newer template magnitude: {self.formatMag(mag)}"
                        )
                    else:
                        logging.debug(
                            f"Found first template magnitude: {self.formatMag(mag)}"
                        )
                    if magIndex <= latestMagIndex:
                        latestMagIndex = magIndex
                        latestMag = mag
                        latestMagOrigin = templateOrigin

        if latestMag and latestMagOrigin:
            self.copyMagnitude(latestMag, origin)
        else:
            logging.info(
                f"Event {eventID} does not contain an origin with any magnitude of type "
                f"{self.magType}."
            )

    def addObject(self, parentID, arg0):
        # process origin references added to events
        originReference = datamodel.OriginReference.Cast(arg0)
        if not originReference:
            return
        try:
            self.processOriginReference(parentID, originReference)
        except Exception as e:
            logging.error(
                f"Error processing origin reference {originReference.originID()} "
                f"of event {parentID}: {e}"
            )

    def updateObject(self, parentID, arg0):
        if not self.updatePreferredOrigin:
            return

        # process preferred origin references of events
        event = datamodel.Event.Cast(arg0)
        if not event:
            return

        orefCount = self.query().loadOriginReferences(event)
        for iOriginRef in range(orefCount):
            oRef = event.originReference(iOriginRef)
            if ( event.preferredOriginID() != oRef.originID() ):
                continue
            try:
                self.processOriginReference(event.publicID(), oRef)
            except Exception as e:
                logging.error(
                    f"Error processing origin reference {originReference.originID()} "
                    f"of event {parentID}: {e}"
                )
            return


def main():
    app = MagnitudeCopy(len(sys.argv), sys.argv)
    return app()


if __name__ == "__main__":
    sys.exit(main())
