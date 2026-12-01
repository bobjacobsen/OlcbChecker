'''
Set up the Message level infrastructure, including 
an underlying CAN serial or TCP GridConnect layer

This runs when imported.
'''

from openlcb.canbus.canphysicallayergridconnect import CanPhysicalLayerGridConnect
from openlcb.canbus.canframe import CanFrame
from openlcb.canbus.canlink import CanLink
from openlcb.canbus.controlframe import ControlFrame

from openlcb.nodeid import NodeID

from queue import Queue
from queue import Empty

import logging
logger = logging.getLogger("TRACE")

# get and process options
import configure

# define common interface for message-level compatibility checks

trace = configure.trace # just to be shorter

# configure the physical link
if configure.hostname is not None : 
    from openlcb.canbus.tcpsocket import TcpSocket
    interface = TcpSocket()
    interface.connect(configure.hostname, configure.portnumber)
else :
    from openlcb.canbus.seriallink import SerialLink
    interface = SerialLink()
    try :
        interface.connect(configure.devicename)
    except Exception as e:
        logger.warning("Failed to open serial port "+configure.devicename+", cannot continue")
        import sys
        sys.exit(10)
    
if trace >= 20 :
    logger.debug("RM, SM are message level receive and send; RL, SL are link (frame) interface; RR, SR are raw socket interface")

def sendToSocket(string) :
    if trace >= 40 : logger.debug("      SR: "+string.strip())
    interface.send(string)

def sendCanFrame(frame) :
    canPhysicalLayerGridConnect.sendCanFrame(frame)

def receiveFrame(frame) : 
    if trace >= 30 : logger.debug("   RL: "+str(frame) )
    frameQueue.put(frame)

class ReportingCanLink (CanPhysicalLayerGridConnect) :
    def sendCanFrame(self, frame): 
        if trace >= 30 : logger.debug("   SL: "+str(frame) )
        try :
            super().sendCanFrame(frame)
        except :
            logger.error ("Error sending CAN Frame, connection lost")
            import sys
            sys.exit(10)

canPhysicalLayerGridConnect = ReportingCanLink(sendToSocket)
canPhysicalLayerGridConnect.registerFrameReceivedListener(receiveFrame)

def processMessage(msg):
    if trace >= 20 : logger.debug("RM: {} from {} {}".format(msg, msg.source, msg.data))
    messageQueue.put(msg)
   
canLink = CanLink(NodeID(configure.ownnodeid))
canLink.linkPhysicalLayer(canPhysicalLayerGridConnect)
canLink.registerMessageReceivedListener(processMessage)

messageQueue = Queue()
frameQueue = Queue()

# put the read on a separate thread
def receiveLoop() :
    # bring the CAN level up
    # print("      SL : link up")
    canPhysicalLayerGridConnect.physicalLayerUp()
    while True:
        try : 
            input = interface.receive()
        except (ConnectionResetError, RuntimeError) :
            # connection broken, have to stop processing
            logger.info("LCC Connection Broken")
            break
        except :
            logger.warning("LCC connection ends")
            break
        if trace >= 40 : logger.debug("      RR: "+input.strip())
        # pass to link processor
        canPhysicalLayerGridConnect.receiveString(input)

import threading
thread = threading.Thread(daemon=True, target=receiveLoop)

# define a routine for checking results
def result(arg1, arg2=None, arg3=None, result=True) :
    # returns True if OK, False if failed
    # If arg1 and arg2 provided
    #   compare those, and fail if not equal; arg3 is then message
    # If only arg1, report it and return result for fail value
    if arg2 is not None :
        if arg1 == arg2 :
            # OK
            print(arg1)
            return True
        else :
            print("{} does not equal {}, FAIL".format(arg1, arg2))
            return False
    else:
        print(arg1)
        return result

# start the process
thread.start()

# if there's no targetnodeid, try to get one with an AME
if configure.targetnodeid is None :
    logger.warning("No target node ID specified, will acquire")
    configure.targetnodeid = "02.01.57.20.00.26"
    
    # check for AMD frame from expected node (might be more than one AMD frame)
    try :
        while True: 
            reply1 = frameQueue.get(True, 1.0)
            if (reply1.header & 0xFF_FFF_000) != 0x10_701_000 :
                logger.debug ("     Skipping - frame was not AMD frame in first part: "+str(reply1))
                continue
        
            # check it carries a node ID
            if len(reply1.data) < 6 :
                logger.debug ("      Skipping - first AMD frame did not carry node ID: "+str(reply1))
                continue
        
            # take first one we get 
            configure.targetnodeid = str(NodeID(reply1.data))
            logger.warning("  Found target node ID "+configure.targetnodeid)
            break  
    except Empty:
        logger.warning("Did not retrieve a target node ID")
        
    # purge any additional traffic
    while True :
        try :
            received = frameQueue.get(True, 0.3) # timeout if no entries
        except Empty:
             break


