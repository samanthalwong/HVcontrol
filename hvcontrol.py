#!/usr/bin/env python

from abc import ABC, abstractmethod
import argparse
import cmd
import configparser
from datetime import datetime,timezone
import ephem
import math
import queue
import readline
import signal
import sys
import subprocess
import threading
import tkinter as tk
import tkinter.ttk as ttk
import tkinter.scrolledtext
import tkinter.messagebox
import time

# list of threaded HVControl objects, each of which communicates with one
# raspberry pi and controls two HV crates
hv_sys = []
mySun = None
TELESCOPE_MIN = 1
TELESCOPE_MAX = 4

root = None

def ping(host):
    """ Returns True if host (str) responds to a ping request."""

    command = ['ping', '-W1', '-q', '-c', '1', host]

    completed_process = subprocess.run(command, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
    return completed_process.returncode == 0

# define events that change state of hv crates
signal_event = threading.Event()
quit_event = threading.Event()
#sun_check_event = threading.Event()

# when sun is above the horizon this event is set, otherwise it is not set.
sun_up_event = threading.Event()
# for safety, we set it upon event creation
sun_up_event.set()

t1_crates_on_button_event = threading.Event()
t1_crates_off_button_event = threading.Event()
t2_crates_on_button_event = threading.Event()
t2_crates_off_button_event = threading.Event()
t3_crates_on_button_event = threading.Event()
t3_crates_off_button_event = threading.Event()
t4_crates_on_button_event = threading.Event()
t4_crates_off_button_event = threading.Event()

#gui_textbox_mutex = threading.Lock()

def update_next_sun_event_info(text_widget, sun_eventQ):
    text_widget.after(1000, lambda: update_next_sun_event_info(text_widget, sun_eventQ))
    while sun_eventQ.qsize():
        try:
            qData = sun_eventQ.get_nowait()
            text_widget.config(text=f'{qData}')
        except queue.Empty:
            pass

def update_gui_clock(text_widget):
    text_widget.config(text=f'{datetime.now().strftime("%F %T")}')
    text_widget.after(1000, lambda: update_gui_clock(text_widget))


def update_interlock_indicator(text_widget, sun_up_event):
    if sun_up_event.is_set():
        text_widget.config(text='ON', background='red')
    else:
        text_widget.config(text='Off', background='green')
    text_widget.after(1000,
                      lambda: update_interlock_indicator(text_widget,
                                                         sun_up_event))



def confirm_quit():
    global quit_event
    global root
    res = tkinter.messagebox.askquestion('Exit HVControl',
                                         'Do you want to quit?')
    if res == 'yes':
        quit_event.set()
        root.destroy()
    else:
        tkinter.messagebox.showinfo('Return', 'Not quitting!')

def signal_handler(sig, frame):
    #global signal_event 
    #global quit_event
    print(f'signal caught: {sig}')
    #signal_event.set()
    # ask user if they really want to quit. if so, then crates need to be
    # shutdown and threads culled.
    #quit_event.set()
    confirm_quit()


def to_tel_ids(*args):
    """Take args and return an inclusive list of telescope ids between
    TELESCOPE_MIN and TELESCOPE_MAX.
    If args == 'all' or is an empty list, return a list of all valid telescope ids."""

    if 'all' in args or len(args) == 0:
        if len(args) > 1:
            print('Error: Can\'t use \'all\' in same command with telescope ids.')
            return () 
        else:
            return list(range(TELESCOPE_MIN, TELESCOPE_MAX + 1))

    tel_list = []
    for c in args:
        try:
            tel_num = int(c)
        except:
            print('Error: Invalid telescope list:', *args, sep=' ')
            return []

        if tel_num >= TELESCOPE_MIN and tel_num <= TELESCOPE_MAX:
            tel_list.append(tel_num)
        else:
            print(f'Error: Telescope ID out of range({c})')
            return []

        # check for duplicates. reject the list if there are any.
        if len(tel_list) != len(set(tel_list)):
            print('Error: Duplicate telescopes in list:', *args, sep=' ')
            return []
            
    return sorted(tel_list)

def hv_crate_power_on(*args):
    global hv_sys
    tel_list = to_tel_ids(*args)
    if len(tel_list) > 0:
        for c in tel_list:
            hv_sys[c - 1].gui_print(f'hv_crate_power_on: power on {c}')
            try:
                #hv_sys[c - 1].turnOn()
                hv_sys[c - 1].on_button_event.set()
            except AttributeError:
                pass

def hv_crate_power_off(*args):
    global hv_sys
    tel_list = to_tel_ids(*args)
    if len(tel_list) > 0:
        for c in tel_list:
            hv_sys[c - 1].gui_print(f'hv_crate_power_off: power off {c}')
            try:
                #hv_sys[c - 1].turnOff()
                hv_sys[c - 1].off_button_event.set()
            except AttributeError:
                pass

def hv_crate_power_status(*args):
    tel_list = to_tel_ids(*args)
    if len(tel_list) > 0:
        for c in tel_list:
            try:
                hv_sys[c - 1].presentState()
            except AttributeError:
                pass

def sun_rise():
    global mySun
    mySun.setState(SunUp())

def sun_set():
    global mySun
    mySun.setState(SunDown())

def sun_status():
    global mySun
    #mySun.presentState()
    if mySun.isSunDown():
        print('Sun is Down!')
    else:
        print('Sun is Up!')

#def sun_times():
    #global mySun
    #print(f'Current Time: {ephem.localtime(ephem.now())}')
    #print(f'{mySun.prev_event_label}: {(ephem.localtime(mySun.prev_event_time)).strftime("%F %T")}, {mySun.next_event_label}: {(ephem.localtime(mySun.next_event_time)).strftime("%F %T")}')
    #print(f'prev_set: {ephem.localtime(mySun.prev_setting)}')
    #print(f'prev_rise: {ephem.localtime(mySun.prev_rising)}')
    #print(f'next_set: {ephem.localtime(mySun.next_setting)}')
    #print(f'next_rise: {ephem.localtime(mySun.next_rising)}')

class TextBox(tkinter.scrolledtext.ScrolledText):
    def __init__(self, textQ, master, **kw):
        super().__init__(master, **kw)
        self.configure(state='disabled')
        self.master = master
        self.textQ = textQ

        self.process_text_q()

    def process_text_q(self):
        self.master.after(200, self.process_text_q)
        while self.textQ.qsize():
            try:
                qData = self.textQ.get_nowait()
                self.configure(state = 'normal')
                text = f'{datetime.now()} {qData}\n'
                self.insert('end', text)
                self.see('end')
                self.configure(state = 'disabled')
            except queue.Empty:
                pass

    #def display_text(self, text):
    #    global gui_textbox_mutex
    #    gui_textbox_mutex.acquire()
    #    try:
    #        self.configure(state='normal')
    #        message = f'{datetime.now()} {text}\n'
    #        self.insert('end', message)
    #        self.see('end')
    #        self.configure(state='disabled')
    #    finally:
    #        gui_textbox_mutex.release()


class HVControlFrame(ttk.Frame):
    # reference to function to write messages to the gui. to use it set it after
    # HVControlFrames and the TextBox objects are created.
    #tb_display_text = None

    def __init__(self, telescope_id, textQ, pi_ping_event, crate0_ping_event, crate1_ping_event,
                 on_button_event, off_button_event, master, **kw):
        super().__init__(master, **kw)

        self.textQ = textQ
        self.telescope_id = telescope_id
        self.telescope_label = ttk.Label(self, text=self.telescope_id)
        #self.telescope_label.place(x=self.winfo_width()/2,
        #                           y=self.winfo_height()/2,
        #                           anchor='center')
        self.telescope_label.grid(row=1, column=1)

        # events that signal changes to the indicators and control power
        self.pi_ping_event = pi_ping_event
        self.crate0_ping_event = crate0_ping_event
        self.crate1_ping_event = crate1_ping_event
        self.on_button_event = on_button_event
        self.off_button_event = off_button_event

        self.pi_label = ttk.Label(self, text='Pi')
        self.pi_label.grid(row=2, column=0, sticky='e')
        self.pi_canvas = tk.Canvas(self, width=20, height=20)
        self.pi_indicator = self.pi_canvas.create_rectangle(0, 0, 20, 20,
                                                            fill='red', outline='black')
        self.pi_canvas.grid(row=2, column=2, sticky='w')

        self.crate0_label = ttk.Label(self, text='Crate 0')
        self.crate0_label.grid(row=3, column=0, sticky='e')
        self.crate0_canvas = tk.Canvas(self, width=20, height=20)
        self.crate0_indicator = self.crate0_canvas.create_rectangle(0, 0, 20, 20,
                                                                    fill='red', outline='black')
        self.crate0_canvas.grid(row=3, column=2, sticky='w')

        self.crate1_label = ttk.Label(self, text='Crate 1')
        self.crate1_label.grid(row=4, column=0, sticky='e')
        self.crate1_canvas = tk.Canvas(self, width=20, height=20)
        self.crate1_indicator = self.crate1_canvas.create_rectangle(0, 0, 20, 20,
                                                                    fill='red', outline='black')
        self.crate1_canvas.grid(row=4, column=2, sticky='w')

        self.power_off_button = ttk.Button(self, text='Crates Off',
                                           command=self.power_off_button_action)
        self.power_off_button.grid(row=5, column=1)

        self.power_on_button = ttk.Button(self, text='Crates On',
                                          command=self.power_on_button_action)
        self.power_on_button.grid(row=6, column=1)

        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        self.grid_columnconfigure(2, weight=1)

        self.grid_rowconfigure(0, weight=1)
        self.grid_rowconfigure(7, weight=1)

        self.update()

    def gui_print(self, txt):
        self.textQ.put(f'{self.telescope_id}: {txt}')

    def update(self):
        """Update indicators based on Events."""
        self.master.after(200, self.update)

        pi_indicator_color = self.pi_canvas.itemcget(self.pi_indicator, 'fill')
        if self.pi_ping_event.is_set() and pi_indicator_color == 'red':
            self.pi_canvas.itemconfig(self.pi_indicator, fill='green')
            self.gui_print(f'Pi is ON')
        elif not self.pi_ping_event.is_set() and pi_indicator_color == 'green':
            self.pi_canvas.itemconfig(self.pi_indicator, fill='red')
            self.gui_print(f'Pi is OFF')

        crate0_indicator_color = self.crate0_canvas.itemcget(self.crate0_indicator,
                                                             'fill')
        if self.crate0_ping_event.is_set() and crate0_indicator_color == 'red':
            self.crate0_canvas.itemconfig(self.crate0_indicator, fill='green')
            self.gui_print(f'Crate 0 is ON')
        elif not self.crate0_ping_event.is_set() and crate0_indicator_color == 'green':
            self.crate0_canvas.itemconfig(self.crate0_indicator, fill='red')
            self.gui_print(f'Crate 0 is OFF')

        crate1_indicator_color = self.crate1_canvas.itemcget(self.crate1_indicator, 'fill')
        if self.crate1_ping_event.is_set() and crate1_indicator_color == 'red':
            self.crate1_canvas.itemconfig(self.crate1_indicator, fill='green')
            self.gui_print(f'Crate 1 is ON')
        elif not self.crate1_ping_event.is_set() and crate1_indicator_color == 'green':
            self.crate1_canvas.itemconfig(self.crate1_indicator, fill='red')
            self.gui_print(f'Crate 1 is OFF')

    def power_on_button_action(self):
        # power on the crate
        self.on_button_event.set()
    def power_off_button_action(self):
        # power off the crate
        self.off_button_event.set()



# sun context
class Sun(threading.Thread):
    # note that hvpis have local lock files that are checked before applying power to hv crates
    # set by looking up sunset & sunrise times on the pis. their observatory coordinates
    # are not guaranteed to be the same as defined here and they use
    # horizon = 0 to put a looser cut on start/stop times.
    _state = None
    _lat = 0.552833  # VERITAS latitude in radians
    _lon = -1.93648 # VERITAS longitude in radians
    _elev = 1275.    # VERITAS height above sea level in meters
    _horizon = math.radians(-6.) 
    #_observer = None
    #_sun = None
    prev_setting = None
    prev_rise = None
    next_setting = None
    next_rising = None
    prev_event_time = None
    next_event_time = None
    prev_event_label = None
    next_event_label = None

    def __init__(self, sun_up_event, stop_event, textQ, next_sun_eventQ):
        self._observer = ephem.Observer()
        self._observer.lat = Sun._lat
        self._observer.lon = Sun._lon
        self._observer.elev = Sun._elev
        self._observer.horizon = Sun._horizon
        self._sun = ephem.Sun()
        self.sun_up_event = sun_up_event
        self.stop_event = stop_event
        self.textQ = textQ
        self.next_sun_eventQ = next_sun_eventQ
        # initialize in the Unknown state
        self.setState(SunUnknown())
        super(Sun, self).__init__()
        
    def _set_times(self):
        """Set previous sun set and next sun rise times."""
        self._observer.date = ephem.now()
        Sun.prev_setting = self._observer.previous_setting(self._sun)
        Sun.prev_rising = self._observer.previous_rising(self._sun)
        Sun.next_setting = self._observer.next_setting(self._sun)
        Sun.next_rising = self._observer.next_rising(self._sun)

    def gui_print(self, msg):
        self.textQ.put(f'Sun: {msg}')

    def _update_state(self, force = False):
        """Determine the current time, compute the times of previous sun
        rise and set (through _set_times()). If the time of the previous sun
        set is before the previous sun rise, then transition the sun state to
        SunUp, otherwise transition the sun state to SunDown."""
        self._set_times()
        if self.prev_setting <= self.prev_rising:
            # previous set is before previous rise: sun is UP
            if self._state == SunDown() or self._state == SunUnknown():
                # transition to sun UP state by calling the sunRise action
                Sun.prev_event_label = 'Rise'
                Sun.prev_event_time = Sun.prev_rising
                Sun.next_event_label = 'Set'
                Sun.next_event_time = Sun.next_setting
                self.sunRise()
        else:
            if self._state == SunUp() or self._state == SunUnknown():
                Sun.prev_event_label = 'Set'
                Sun.prev_event_time = Sun.prev_setting
                Sun.next_event_label = 'Rise'
                Sun.next_event_time = Sun.next_rising
                self.sunSet()

    def setState(self, state):
        """Set the state directly."""
        #print(f'Sun: Transitioning to {type(state).__name__}')
        self._state = state
        # backreference to this object given to the sun state object, so that
        # the state object can change the current state held in this object.
        self._state.sun = self

    def presentState(self):
        """Print the current state."""
        self.gui_print(f'state: {type(self._state).__name__}')

    def sunRise(self):
        """Perform the sunRise action on the current state."""
        self.gui_print(f'SUN RISE - Turning off the crates.')
        self._state.sunRise()
        self.sun_up_event.set()
        # emit an event
        self.next_sun_eventQ.put(f'{Sun.next_event_label.upper()}: {(ephem.localtime(Sun.next_event_time)).strftime("%F %T")}')
        self.gui_print(f'Next Sun event: {Sun.next_event_label}: {ephem.localtime(Sun.next_event_time)}')
        hv_crate_power_off()

    def sunSet(self):
        """Perform the sunSet action on the current state."""
        self._state.sunSet()
        self.sun_up_event.clear()
        # emit an event
        self.next_sun_eventQ.put(f'{Sun.next_event_label} {(ephem.localtime(Sun.next_event_time)).strftime("%F %T")}')
        self.gui_print(f'Next Sun event: {Sun.next_event_label}: {ephem.localtime(Sun.next_event_time)}')

    def isSunDown(self):
        return type(self._state).__name__ == 'SunDown'

    def getNextEvent(self):
        return Sun.next_event_label, Sun.next_event_time

    def run(self):
        self.presentState()


        while not self.stop_event.wait(1):
            # thread main loop. every N seconds update the sun state, with
            # the goal of turning off the HV crates automatically when the
            # run is about to rise.
            self._update_state()

        print('Sun: thread exiting.')


class SunState(ABC):
    """Class to describe sun states. Three states should be defined (each
    as their own class which inherits from this abstract base class:
    SunDown
    SunUp
    SunUnknown

    Two actions are defined:
    SunSet
    SunRise

    When an action is invoked, the object will transition to the appropriate
    state. Transitions for this class are

    Initial State     Action     Resultant State
    -------------     ------     ---------------
    SunDown           sunRise    SunUp
    SunDown           sunSet     SunDown
    SunUp             sunRise    SunUp
    SunUp             setSet     SunDown
    SunUnknown        sunRise    SunUp
    SunUnknown        sunSet     SunDown
    """

    @property
    def sun(self):
        return self._sun

    @sun.setter
    def sun(self, sun: Sun):
        self._sun = sun 

    @abstractmethod
    def __eq__(self, other):
        return

    @abstractmethod
    def sunRise(self):
        return

    @abstractmethod
    def sunSet(self):
        return

class SunUp(SunState):
    """Class to define the sun and handle transitions when sun is in
    SunUp state.

    Actions and resulting states:

    Action     Resulting state
    ------     ---------------
    sunRise    SunUp
    sunSet     SunDown
    """
    def __eq__(self, other):
        return isinstance(other, SunUp)
    def sunRise(self):
        #print('sunUp.runRise(): sun is already UP, no action.')
        return
    def sunSet(self):
        #print('sunUp.sunSet(): transition to state sunDown.')
        self.sun.setState(SunDown())

class SunDown(SunState):
    """Class to define the sun in SunDown state."""
    def __eq__(self, other):
        return isinstance(other, SunDown)
    def sunRise(self):
        #print('sunDown.sunRise(): transition to state sunUp.')
        self.sun.setState(SunUp())
    def sunSet(self):
        #print('sunDown.sunSet(): sun is already DOWN, no action.')
        return

class SunUnknown(SunState):
    """Class to define the sun in an unknown state. It is used in sun
    event handling thread when the Sun object is instantiated before the
    thread begins running.

    No transitions into or out of the SunUnknown state are possible through
    the sunRise or sunSet actions are possible. Therefore the sun state
    must explicitly be determined and assigned when the thread run method
    is actually called."""
    def __eq__(self, other):
        return isinstance(other, SunUnknown)
    def sunRise(self):
        self.sun.setState(SunUp())
    def sunSet(self):
        self.sun.setState(SunDown())

class Rpi:
    _ip = None
    _indicator = None

    def __init__(self, ip, pi_ping_event):
        self._ip = ip
        self.pi_ping_event = pi_ping_event

    def ping(self):
        p = ping(self._ip)
        if p:
            self.pi_ping_event.set()
        else:
            self.pi_ping_event.clear()
        return p

    def powerOnCrates(self):
        # ssh to rpi and issue power on command
        # ssh keys need to be in place for this method to work properly
        command = ['ssh', f'pi@{self._ip}', 'python3', '/usr/local/veritas/HV_Relay.py', '-s', '1']
        completed_process = subprocess.run(command, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL)
        return completed_process.returncode == 0

    def powerOffCrates(self):
        # ssh to rpi and issue power off command
        # ssh keys need to be in place for this method to work properly
        command = ['ssh', f'pi@{self._ip}', 'python3', '/usr/local/veritas/HV_Relay.py', '-s', '0']
        completed_process = subprocess.run(command, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL)
        return completed_process.returncode == 0

    def __str__(self):
        return f'Rpi: {self._ip}, {self.pi_ping_event.is_set()}'
        
    def __repr__(self):
        return f'Rpi({self._ip}, {self.pi_ping_event})'

# crate context
class HVControl(threading.Thread):
    #_telId = None
    #_state = None
    #_crate_ips = None    # order must be [crate0_ip, crate1_ip]
    #_rpi_ip = None
    #_rpi = None

    # store True or False for each HV crate in a telescope based
    # on ping
    crate_pings = []
    crate_indicator = []

    def __init__(self, crateId, crate_ips, rpi_ip,
                 pi_ping_event, crate0_ping_event, crate1_ping_event,
                 sun_up_event,
                 on_button_event, off_button_event, stop_event, textQ):
        self.telId = crateId
        self.pi_ping_event = pi_ping_event
        self.crate0_ping_event = crate0_ping_event
        self.crate1_ping_event = crate1_ping_event
        self.sun_up_event = sun_up_event
        self.on_button_event = on_button_event
        self.off_button_event = off_button_event
        self.stop_event = stop_event
        self.textQ = textQ
        self.setState(CrateUnknown(self.sun_up_event))
        self._crate_ips = crate_ips
        self._rpi_ip = rpi_ip
        self._rpi = Rpi(self._rpi_ip, self.pi_ping_event)
        self.crate_pings = [False for c in self._crate_ips]
        self.crate_indicator = [False for c in self._crate_ips]
        super(HVControl, self).__init__()

    def __str__(self):
        return f'HVControl {self.telId}:\nIPs: {self._crate_ips}\nCratePing: {self.crate_pings}\nRpi: {self._rpi}\nState:{type(self._state).__name__}'
    
    def __repr__(self):
        return f'HVControl({self.telId}, {type(self._state).__name__}, {self._crate_ips}, {repr(self._rpi)})' 

    def gui_print(self, txt):
        self.textQ.put(f'HVControl {self.telId}: {txt}')


    def setState(self, state):
        self.gui_print(f'HVControl {self.telId}: Transitioning to {type(state).__name__}')
        self._state = state
        self._state._crate = self

    def presentState(self):
        self.gui_print(f'HVControl {self.telId}: crateState: {type(self._state).__name__}')
        self.printCratePings()

    def printCratePings(self):
        self.gui_print(f'{self.telId}: PING: [{self.crate_pings[0]}]  [{self.crate_pings[1]}]')

    def turnOn(self):
        if self.on_button_event.is_set():
            self.gui_print(f'HVControl {self.telId}: Attempting to turn ON crate.')
            #if self._rpi.powerOnCrates():
            self._state.turnOn()
            #else:
            #    self.gui_print(f'HVControl {self.telId}: Failed to turn on crates.')
        self.on_button_event.clear()

    def turnOff(self):
        if self.off_button_event.is_set():
            self.gui_print(f'HVControl {self.telId}: Attempting to turn OFF crate.')
            if self._rpi.powerOffCrates():
                self._state.turnOff()
            else:
                self.gui_print(f'HVControl {self.telId}: Failed to turn off crates.')
        self.off_button_event.clear()

    def _initCrateState(self):
        """Call to initialize the state of HV crates when beginning
        the controlling thread. If either crate responds to a ping,
        then the state is "on", otherwise state is "off"."""
        self.crate_pings = list(map(ping, self._crate_ips))
        if True in self.crate_pings:
            self.gui_print(f'HVControl {self.telId}: _initCrateState: on')
            self.setState(CrateOn(self.sun_up_event))
        else:
            self.gui_print(f'HVControl {self.telId}: _initCrateState: off')
            self.setState(CrateOff(self.sun_up_event))

    def run(self):
        self._initCrateState()
        while not self.stop_event.wait(1):
            # ping rpi and update the indicator
            self._rpi.ping()

            # ping crates and update the indicators
            self.crate_pings = list(map(ping, self._crate_ips))
            if self.crate_pings[0]:
                self.crate0_ping_event.set()
            else:
                self.crate0_ping_event.clear()
            if self.crate_pings[1]:
                self.crate1_ping_event.set()
            else:
                self.crate1_ping_event.clear()

            if self.on_button_event:
                self.turnOn()
            if self.off_button_event:
                self.turnOff()

        print(f'HVControl {self.telId}: thread exiting. Shutting down crates and waiting 2 seconds...')
        self.turnOff()
        time.sleep(2)
        # when thread ends, shutdown the crates
        self.crate_pings = list(map(ping, self._crate_ips))
        if True in self.crate_pings:
            if self.crate_pings[0]:
                print(f'HVControl {self.telId}: Crate 0 is still ON! Manually turn it off!')
            if self.crate_pings[1]:
                print(f'HVControl {self.telId}: Crate 1 is still ON! Manually turn it off!')
        else:
            print(f'HVControl {self.telId}: Crates appear to be shutdown.')

class CrateState(ABC):
    def __init__(self, sun_up_event):
        self._crate = None
        self._sun_up_event = sun_up_event

    @property
    def crate(self):
        return self._crate

    @crate.setter
    def crate(self, crate):
        self._crate = crate

    @abstractmethod
    def __eq__(self, other):
        return

    @abstractmethod
    def turnOn(self):
        return

    @abstractmethod
    def turnOff(self):
        return

# concrete states
class CrateOff(CrateState):
    def __eq__(self, other):
        return isinstance(other, CrateOff)
    def turnOn(self):
        if not self._sun_up_event.is_set():
            if self.crate._rpi.powerOnCrates():
                self.crate.setState(CrateOn(self.crate.sun_up_event))
            else:
                self.crate.gui_print('POWER ON CRATES FAILED')
        else:
            print(f'T{self.crate.telId}: Can\'t power on crates when sun is up.', file=sys.stderr)
            self.crate.gui_print('Can\'t power on crates when sun is up.')
    def turnOff(self):
        #print('Crate is already turned OFF.')
        return

class CrateOn(CrateState):
    def __eq__(self, other):
        return isinstance(other, CrateOn)
    def turnOn(self):
        #print('Crate is already ON.')
        return
    def turnOff(self):
        self.crate.setState(CrateOff(self.crate.sun_up_event))

class CrateUnknown(CrateState):
    """Crate state that is set when an HVControl object is instantiated.
    It is not possible turn on or turn off the crate from this state."""
    def __eq__(self, other):
        return isinstance(other, CrateUnknown)
    def turnOn(self):
        return
    def turnOff(self):
        return


if __name__ == '__main__':
    # parse command line arguments
    parser = argparse.ArgumentParser()
    parser.add_argument('-f', '--file', default='hvcontrol.ini',
                        help='Configuration file name')
    parser.add_argument('-v', '--verbose', action='count', default=0,
                        help='Increase output verbosity')
    args = parser.parse_args()

    # setup signal handling
    #signal.signal(signal.SIGINT, signal_handler)
    #signal.signal(signal.SIGHUP, signal_handler)

    # read in the system configuration
    config = configparser.ConfigParser()
    try:
        config.read_file(open(args.file))
    except FileNotFoundError:
        print(f'Can\'t read configuration file {args.file}', file=sys.stderr)
        sys.exit(1)

    textQ = queue.Queue()

    # init gui window
    root = tk.Tk()
    root_width = 1200
    root_height = 900
    root.geometry(f'{root_width}x{root_height}')
    root.minsize(800, 450)
    root.title('hvcontrol')
    style = ttk.Style()
    #style.theme_use('classic')
    root.update()

    root.protocol("WM_DELETE_WINDOW", confirm_quit)

    f1_width = root_width
    f1_height = root_height*0.750
    f1 = ttk.Frame(root, width=f1_width, height=f1_height*0.750)
    f2_width = root_width
    f2_height = root_height*0.125
    f2 = ttk.Frame(root, width=f2_width, height=f2_height*0.125)
    f3_width = root_width
    f3_height = root_height*0.125
    f3 = ttk.Frame(root, width=f3_width, height=f3_height*0.125)

    f1.grid(column=0, row=0, sticky='nsew')
    f2.grid(column=0, row=1, sticky='nsew')
    f3.grid(column=0, row=2, sticky='nsew')

    root.grid_columnconfigure(0, weight=1)
    root.grid_rowconfigure(0, weight=1)
    root.grid_rowconfigure(1, weight=1)
    root.grid_rowconfigure(2, weight=1)

    hvf_width = f1_width*0.25
    hvf_height = f1_height*0.75

    t1_pi_ping_event = threading.Event()
    t1_crate0_ping_event = threading.Event()
    t1_crate0_ping_event.clear()
    t1_crate1_ping_event = threading.Event()
    t1_crate1_ping_event.clear()
    t1_control_event = threading.Event()
    hvf1 = HVControlFrame('T1', textQ, t1_pi_ping_event, t1_crate0_ping_event, t1_crate1_ping_event,
                          t1_crates_on_button_event, t1_crates_off_button_event,
                          f1, width=hvf_width, height=hvf_height,
                          borderwidth=5, relief='ridge')
    t2_pi_ping_event = threading.Event()
    t2_crate0_ping_event = threading.Event()
    t2_crate1_ping_event = threading.Event()
    t2_control_event = threading.Event()
    hvf2 = HVControlFrame('T2', textQ, t2_pi_ping_event, t2_crate0_ping_event, t2_crate1_ping_event,
                          t2_crates_on_button_event, t2_crates_off_button_event,
                          f1, width=hvf_width, height=hvf_height,
                          borderwidth=5, relief='ridge')
    t3_pi_ping_event = threading.Event()
    t3_crate0_ping_event = threading.Event()
    t3_crate1_ping_event = threading.Event()
    t3_control_event = threading.Event()
    hvf3 = HVControlFrame('T3', textQ, t3_pi_ping_event, t3_crate0_ping_event, t3_crate1_ping_event,
                          t3_crates_on_button_event, t3_crates_off_button_event,
                          f1, width=hvf_width, height=hvf_height,
                          borderwidth=5, relief='ridge')

    t4_pi_ping_event      = threading.Event()
    t4_crate0_ping_event  = threading.Event()
    t4_crate1_ping_event  = threading.Event()
    t4_control_event = threading.Event()
    hvf4 = HVControlFrame('T4', textQ, t4_pi_ping_event, t4_crate0_ping_event, t4_crate1_ping_event,
                          t4_crates_on_button_event, t4_crates_off_button_event,
                          f1, width=hvf_width, height=hvf_height,
                          borderwidth=5, relief='ridge')

    hvf1.grid(column=0, row=0, sticky='nsew')
    hvf2.grid(column=1, row=0, sticky='nsew')
    hvf3.grid(column=2, row=0, sticky='nsew')
    hvf4.grid(column=3, row=0, sticky='nsew')

    f1.grid_columnconfigure(0, weight=1)
    f1.grid_columnconfigure(1, weight=1)
    f1.grid_columnconfigure(2, weight=1)
    f1.grid_columnconfigure(3, weight=1)
    f1.grid_rowconfigure(0, weight=1)

    # this is the main text display area. all gui messages are displayed here.
    # TextBox is a custom class that inherits from tkinter's ScrolledText class
    # messages to it are passed through the textQ
    text_box = TextBox(textQ, f2)
    text_box.grid(column=0, row=0, sticky='nsew')
    f2.grid_columnconfigure(0, weight=1)
    f2.grid_rowconfigure(0, weight=1)
    #HVControlFrame.tb_display_text = text_box.display_text

    tf3 = ttk.Frame(f3, width=f3.winfo_width(), height=f3.winfo_height(),
                borderwidth=5, relief='ridge')
    tf3.grid(column=0, row=0, sticky='nsew')
    f3.grid_columnconfigure(0, weight=1)
    f3.grid_rowconfigure(0, weight=1)
    current_time_label = ttk.Label(tf3, text='Current time')
    current_time_label.grid(row=1, column=0, sticky='e',
                            padx=(20, 0), pady=(0, 0))
    current_time_text = tk.Label(tf3, width=20, height=1)
    current_time_text.config(text=f'{datetime.now().strftime("%F %T")}')
    current_time_text.grid(row=1, column=1, sticky='w',
                           padx=(20, 0), pady=(0, 0))

    # next_sun_event_time displays the next sun event time (time of either the
    # next rise or set).
    next_sun_event_time_label = ttk.Label(tf3, text='Next sun event')
    next_sun_event_time_label.grid(row=2, column=0, sticky='e',
                                   padx=(20, 0), pady=(0, 0))
    next_sun_event_time_text = tk.Label(tf3, width=20, height=1)
    #next_sun_event_time_text.config(text=f'{datetime.now().strftime("%F %T")}')
    next_sun_event_time_text.grid(row=2, column=1, sticky='w',
                                  padx=(20, 0), pady=(0, 0))


    style.configure('InterlockLabel.TLabel', width=20, height=1)
    interlock_label = ttk.Label(tf3, text='Interlock')
    interlock_label.grid(row=3, column=0, sticky='e',
                         padx=(20, 0), pady=(0,0))
    style.configure('InterlockIndicator.TLabel', width=20, height=1,
                    background='red')
    interlock_indicator = tk.Label(tf3, width=20, height=1)
    interlock_indicator.config(text=f'Unknown', foreground='white',
                               background='black')
    interlock_indicator.grid(row=3, column=1, sticky='w',
                         padx=(20, 0), pady=(0,0))

    #sun_indicator = tk.Label(tf3, width = 20, height = 1)
    #sun_indicator.config(text=f'Unknown', foreground='white',
    #                     background='black')
    #sun_indicator.grid(row=2, column=2, sticky='w',
    #                   padx=(20,0), pady=(0,0))

    power_on_all_button = ttk.Button(tf3, text='Power On All', command=hv_crate_power_on)
    power_on_all_button.grid(row=1, column=3, sticky='e',
                             padx=(20, 20))
    power_off_all_button = ttk.Button(tf3, text='Power Off All', command=hv_crate_power_off)
    power_off_all_button.grid(row=2, column=3, sticky='e',
                              padx=(20, 20))

    quit_button = ttk.Button(tf3, text='Quit', command=confirm_quit)
    quit_button.grid(row=3, column=0, sticky='w', padx=(20, 0))

    tf3.grid_columnconfigure(0, weight=1)
    tf3.grid_columnconfigure(1, weight=1)
    tf3.grid_columnconfigure(2, weight=1)
    tf3.grid_columnconfigure(3, weight=1)
    tf3.grid_rowconfigure(0, weight=1)
    tf3.grid_rowconfigure(4, weight=1)
    tf3.update()

    print('Starting HVControl.')

    # init sun state machine
    next_sun_event_queue = queue.Queue()
    mySun = Sun(sun_up_event, quit_event, textQ, next_sun_event_queue)
    mySun.presentState()

    update_next_sun_event_info(next_sun_event_time_text, next_sun_event_queue)
    update_gui_clock(current_time_text)
    update_interlock_indicator(interlock_indicator, sun_up_event)

    hv_sys = [None]*4
    for tel in config.sections():
        if tel == 'T1':
            hv_sys[0] = HVControl(1, (config['T1']['crate0_ip'],
                                      config['T1']['crate1_ip']),
                                  config['T1']['rpi_ip'],
                                  t1_pi_ping_event,
                                  t1_crate0_ping_event,
                                  t1_crate1_ping_event,
                                  sun_up_event,
                                  t1_crates_on_button_event,
                                  t1_crates_off_button_event,
                                  quit_event, textQ)
        elif tel == 'T2':
            hv_sys[1] = HVControl(2, (config['T2']['crate0_ip'],
                                      config['T2']['crate1_ip']),
                                  config['T2']['rpi_ip'],
                                  t2_pi_ping_event,
                                  t2_crate0_ping_event,
                                  t2_crate1_ping_event,
                                  sun_up_event,
                                  t2_crates_on_button_event,
                                  t2_crates_off_button_event,
                                  quit_event, textQ)
        elif tel == 'T3':
            hv_sys[2] = HVControl(3, (config['T3']['crate0_ip'],
                                      config['T3']['crate1_ip']),
                                  config['T3']['rpi_ip'],
                                  t3_pi_ping_event,
                                  t3_crate0_ping_event,
                                  t3_crate1_ping_event,
                                  sun_up_event,
                                  t3_crates_on_button_event,
                                  t3_crates_off_button_event,
                                  quit_event, textQ)
        elif tel == 'T4':
            hv_sys[3] = HVControl(4, (config['T4']['crate0_ip'],
                                      config['T4']['crate1_ip']),
                                  config['T4']['rpi_ip'],
                                  t4_pi_ping_event,
                                  t4_crate0_ping_event,
                                  t4_crate1_ping_event,
                                  sun_up_event,
                                  t4_crates_on_button_event,
                                  t4_crates_off_button_event,
                                  quit_event, textQ)
    #print(hv_sys)

    mySun.start()
    for _, thread in enumerate(hv_sys):
        thread.start()

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGHUP, signal_handler)

    root.mainloop()
    
    # wait for threads to exit
    print('Attempting to kill crate control threads.')
    print('If this program doesn\'t cleanly exit and doesn\'t return control to the shell,')
    print('kill this script manually and KEY OFF ALL CRATES BY HAND IF LEAVING FOR THE NIGHT.')
    for _, thread in enumerate(hv_sys):
        thread.join()

    mySun.join()
