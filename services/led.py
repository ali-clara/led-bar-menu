# Script for interfacing with the neopixels
import time
import yaml
import os
import numpy as np
import concurrent.futures
import platform

# We're on the pi
if platform.system() == "Linux" and platform.uname()[1] == "raspberrypi":
    print("Running on real hardware")
    import board
    import neopixel
    # Run from this script
    try:
        import recipe_parsing_helpers as recipe
        import parameter_helpers as params
        from threads_helpers import RepeatTimer
    # Run from the main script
    except ImportError:
        from services import recipe_parsing_helpers as recipe
        from services import parameter_helpers as params
        from services.threads_helpers import RepeatTimer
# We're on the laptop or other
else:
    print(f"Could not detect neopixel hardware. Running in shadow environment on {platform.system()}")
    try: # run from this script
        import simulated_neopixel as neopixel
        from simulated_neopixel import board
        import recipe_parsing_helpers as recipe
        import parameter_helpers as params
        from threads_helpers import RepeatTimer
    except ImportError: # run from the main script
        import services.simulated_neopixel as neopixel
        from services.simulated_neopixel import board
        from services import recipe_parsing_helpers as recipe
        from services import parameter_helpers as params
        from services.threads_helpers import RepeatTimer
    
# Find the 'global' directory path
dir_path = os.path.join(os.path.dirname( __file__ ), os.pardir)

class LED:
    def __init__(self, main_menu:recipe.Menu):
        # Initialize the NeoPixel strip with GPIO pin 10 (needed for not running this with SUDO privileges),
        # 255 lights, and 20% brightness. Auto_write means we're going to need to call pixels.show() whenever we want them lit up
        self.num_lights = 255
        self.pixels = neopixel.NeoPixel(board.D10, self.num_lights, brightness=0.2, auto_write=False)
        # Make sure our strip is off
        self.pixels.fill((0,0,0))
        self.pixels.show()

        self.main_menu = main_menu

        # Timer to turn off the lights after 10 minutes
        # def dummy():
        #     print(time.monotonic())
        # self.lights_timer = RepeatTimer(5, dummy)
        lights_off_time = 10.0*60.0 # 10 mins converted to seconds
        self.lights_timer = RepeatTimer(lights_off_time, self.all_off)
        self.lights_timer.start()

        # Dictionary of spirit:location, where 'location' is NOT a neopixel address (e.g A7 not 150)
        # all_ingredients, self.spirit_loc_dict = self.main_menu.load_all_ingredients()
        # Pull a list of all used locations from the values of that dictionary
        used_locations = set(self.main_menu.spirit_dict.values())

        self.load_and_sort_cabinet_locs()
        self.load_cabinet_xy()

        # Find the difference between "used locations" and "cabinet locations" to get "non cabinet locations"
        # E.g "fridge" "bowl" "cart" etc
        self.non_cabinet_locations = used_locations.difference(self.all_cabinet_locations)
        try:
            self.non_cabinet_locations.remove("none")
        except KeyError as e:
            print(e)

        # Initialize colors
        self.load_colors()
    
    def shutdown(self):
        self.lights_timer.cancel()
        self.all_off()
        params.add_or_update_param("lights_timer_on", False)
    
    def update(self):
        print("Updating LED locations")
        self.main_menu.update()

# -------------------- LOCATION PARSING -------------------- #    
    
    def load_and_sort_cabinet_locs(self):
        # Dictionary of location:[neopixel start, neopixel stop]
        with open(dir_path+"/config/led_locs_final.yml") as stream:
            self.led_loc_dict = yaml.safe_load(stream)
        # Pull the list of all locations from the keys of that dictionary
        self.all_cabinet_locations = list(self.led_loc_dict.keys())
        self.all_cabinet_locations.sort()
    
    def load_cabinet_xy(self):
        with open(dir_path+"/config/led_coords_final.yml") as stream:
            self.led_coord_dict = yaml.safe_load(stream)
    
    def get_cabinet_location(self, spirit):
        # Read in the location of the given spirit. 
        # This is in a try-except block because god knows I can't predict everything we might accidentally do to the yamls
        try:
            cabinet_location = self.main_menu.spirit_dict[spirit].strip()
        # If it's not in the cabinet, let us know and light up the area near the pi
        except KeyError as e:
            print(f"Key error in accessing cabinet locations: {e}")
            cabinet_location = None
        else:
            # If we've found something that's not in the cabinet, light up the area by the Pi
            if cabinet_location in self.non_cabinet_locations:
                cabinet_location = "G18"

        return cabinet_location
    
    def _get_brightness_scalar(self, location:str):
        """Returns a scalar between 0-1 based on the cabinet location. All values manually determined

        Args:
            location (str): Cabinet location (e.g "A7")

        Returns:
            float: value between 0-1, where 0 is off and 1 is max bright
        """
        
        if "A" in location:
            return 1
        elif "B" in location or "C" in location or "D" in location or "E" in location or "F" in location:
            return 0.5
        elif "G" in location:
            return 0.3
        elif "H" in location or "I" in location or "J" in location or "K" in location or "L" in location or "M" in location or "N" in location:
            return 0.2
        else:
            print("Not a standard led location")
            return 0.4

# -------------------- COLORS -------------------- #

    def load_colors(self):

        # these MUST be named a color that HTML recognizes or they won't
        # show up on the website. Hence lightSkyBlue and gold
        self.rainbow_dict = {"gold": (255, 237, 0), # yellow
                            "firebrick": (228, 3, 3), # red
                            "darkorange": (255, 69, 0),
                            "forestgreen": (0, 255, 10),
                            "royalblue": (0, 77, 255),
                            "darkviolet": (117, 7, 135),
                            "white": (255, 255, 255),
                            "hotpink": (255, 105, 180),
                            "lightskyblue": (0, 191, 255), # light blue
                            "saddlebrown": (139, 69, 19), # brown
                            }
        
        self.unused_colors = list(self.rainbow_dict.values())

        self.assign_colors_by_spirit_type()

    def assign_colors_by_spirit_type(self):
        self.spirit_color_dict = {}
        # Dict of {category: [spirit1, spirit2]}, where the categories are the standard base spirits + liqueur + amaro
        categories_dict = self.main_menu.load_categories() 
        # Assign each spirit a color based on their category. Colors are pulled from the rainbow dict
        for i, category in enumerate(categories_dict):
            color = list(self.rainbow_dict.keys())[i]
            for spirit in categories_dict[category]:
                self.spirit_color_dict.update({spirit: color})

    def get_rainbow_color(self):
        # Grab the next color in the rainbow
        # When we run out of colors, reset the rainbow and continue
        if len(self.unused_colors) == 0:
            self.unused_colors = list(self.rainbow_dict.values())
        
        return self.unused_colors.pop(0)
    
    def get_color_by_spirit(self, spirit):
        try:
            color_name = self.spirit_color_dict[spirit]
            color = self.rainbow_dict[color_name]
        except KeyError as e:
            print(f"Error in assigning color. {e} is not a valid dictionray key")
            color = self.rainbow_dict["brown"]
        
        return color

    def get_color_name_from_rgb(self, rgb:tuple):
        names = list(self.rainbow_dict.keys())
        colors = list(self.rainbow_dict.values())
        index = colors.index(rgb)
        return names[index]


# -------------------- LIGHTS -------------------- #

    def illuminate_spirits_by_group(self, group_list, flash=False, verbose=False):
        # """_summary_

        # Args:
        #     spirit_list (list): This is a LIST OF LISTS grouped by ingredient in the recipe. 
        #     So a Gin&Tonic might look like [[gin1, gin2, gin3], [tonic]]
        # """
        print(group_list)

        used_colors = []

        for spirit_list in group_list:
            color = self.get_rainbow_color()
            used_colors.append(self.get_color_name_from_rgb(color))
            print(color)
            for spirit in spirit_list:
                print(spirit)
                self.illuminate_spirit(spirit, color, flash, verbose)

        return used_colors

    
    def illuminate_spirit(self, spirit_input, color=None, flash=False, verbose=True):
        ## should return success/failure
        if type(spirit_input) == str:
            spirit_input = recipe.format_as_inventory(spirit_input)
            print("---")
            print(spirit_input)
            # Get loc
            cabinet_location = self.get_cabinet_location(spirit_input)
            # Assign a color
            # color = self.get_color_by_spirit(spirit)
            if not color:
                color = self.get_rainbow_color()
            # Light em up
            self.illuminate_location(cabinet_location, color, flash, verbose)
        else:
            print("Tried to illuminate a spirit that wasn't a string type. Hmm.")

    def illuminate_location(self, location:str, color=None, flash=False, verbose=False):  
        
        print(location)      
        # Check if our location is valid. If it's not, flag and return
        if location not in self.all_cabinet_locations:
            if location == "none":
                print(f"Spirit out of stock, inventory location ''{location}''")
            else:
                print(f"'{location}' is not a valid cabinet location. Should be a string of the form 'A7', etc.")
            return
        # If we're good, get the neopixel range that corresponds to the cabinet location
        neopixel_range = self.led_loc_dict[location]
        
        # Then get color and brightness
        # TODO - more than just random colors. Website-chosen, themed, etc
        if not color:
            color = self.get_rainbow_color()
        brightness = self._get_brightness_scalar(location)

        if verbose:
            print(f"location: {location.strip()}")
            print(f"color: {color}")
            print(f"brightness: {brightness}")
            print(f"pixels: {neopixel_range}")

        # Light em up
        if flash:
            self.range_flash(neopixel_range, color, brightness)

        else:
            for start, stop in neopixel_range:
                self.set_pixels_from_range(start, stop, color, brightness)
                if verbose:
                    print(f"lit up {start} through {stop}")
                self.pixels.show()

        # Finally, reset our timer that turns lights off after 10mins of no use
        self.lights_timer.reset()

    def all_on(self, color=(255, 255, 0)):
        self.pixels.fill(color)
        self.pixels.show()

    def all_off(self):
        # self.forbid_flashing()
        self.pixels.fill((0,0,0))
        self.pixels.show()
    
    def set_pixels_from_range(self, start_pix: int, stop_pix: int, color=(255,255,0), brightness=0.1):
        # Doesn't turn anything on, just updates the self.pixels variable with the right color
        # Must call self.pixels.show() afterward
        scaled_color = brightness*np.array(color)
        int_scaled_color = scaled_color.astype(int)
        for i in range(start_pix, stop_pix+1):
            try:
                self.pixels[i] = int_scaled_color
            except IndexError:
                pass
    
    def range_flash(self, neopixel_range, color, brightness, time_on=0.5, time_off=0.5):
        """Flashes a given neopixel range on and off.

        Args:
            neopixel_range (_type_): _description_
            color (_type_): _description_
            brightness (_type_): _description_
            time_on (float, optional): _description_. Defaults to 0.5.
            time_off (float, optional): _description_. Defaults to 0.5.
        """

        params_dict = params.read()

        while params_dict["flashing"]:

            params_dict = params.read()

            for start, stop in neopixel_range:
                self.set_pixels_from_range(start, stop, color, brightness)
            self.pixels.show()
            print("on")
            time.sleep(time_on)
            
            for start, stop in neopixel_range:
                self.set_pixels_from_range(start, stop, color=(0,0,0), brightness=0)
            self.pixels.show()
            print("off")
            time.sleep(time_off)

# -------------------- ANIMATIONS -------------------- # 

    def coord_from_pix(self, pix):
        return float(self.led_coord_dict[pix]["x"]), float(self.led_coord_dict[pix]["y"])
    
    def animate_generalized(self, animate_function, time_end, time_step=0.1, **kwargs):
        loop_end = int(time_end / time_step)
        for t in range(loop_end):
            for i in range(self.num_lights):
                x, y = self.coord_from_pix(i)
                pix_brightness = animate_function(t, x, y, loop_end, **kwargs)
                scaled_color = pix_brightness*np.array((255,255,0))
                int_scaled_color = scaled_color.astype(int)
                self.pixels[i] = int_scaled_color
                if i == 45:
                    print(pix_brightness)
            
            self.pixels.show()
            time.sleep(time_step)

    def splash(self, t, x, y, t_max, **kwargs):

        try:
            center_x = kwargs["cx"]
            center_y = kwargs["cy"]
        except Exception as e:
            print(e)
            center_x = 15
            center_y = 30

        r_t = np.sqrt((x - center_x)**2 + (y - center_y)**2)
        r_max = 15

        mag_dropoff = 1 - t/t_max
        ripple_width = 0.5 # larger makes thinner (technically slope of hidden cone)

        z = (1 - ripple_width*np.abs(r_t - r_max*(t/t_max))) * mag_dropoff

        return max(z, 0)
    
    def screensaver(self, t, x, y, t_max, **kwargs):
        # cabinet dims
        x_max = 30
        y_max = 60

        # there's gotta be a better way to check if something is in a dictionary, but here's
        # quick and dirty
        try:
            center_x = kwargs["cx"]
            center_y = kwargs["cy"]
            r_ball = kwargs["rball"]
        except Exception as e:
            print(e)
            center_x = 15
            center_y = 30
            r_ball = 2

        t_m = t_max - t
        x_t = np.abs(x_max - np.abs(center_x + t_m - x_max))
        y_t = np.abs(y_max - np.abs(center_y + t_m - y_max))

        z = min((1 - np.abs(x_t - x)/r_ball), (1 - np.abs(y_t - y)/r_ball))

        return max(z, 0)
    
    def animate_rainbow(self, wait=0.1):
        """Animates a subtly color-changing rainbow across all pixels
        """
        # Read params -- this pulls from an external file that's updated by other parts of the website. This allows us to kill the animation
        # from elsewhere on the website, and it has proper read/write locking. If the animation isn't going to run forever, this isn't necessary
        params_dict = params.read()
        
        i = 0
        while params_dict["animation"]: # while we're allowed to be animating...
            # Update our reference
            params_dict = params.read()
            # Loop through each pixel in the string and set its color
            for j in range(self.num_lights):
                try:
                    # Set color based on pixel location and loop index, modulo the number of lights. Keeps us rainbowing indefinitely
                    self.pixels[j] = self._wheel((i+j)%self.num_lights) 
                # Make sure we don't crash because of any funny business
                except IndexError as e:
                    print(e)
            # Update colors all at once
            self.pixels.show()
            # Incrememt time and iteration
            time.sleep(wait)
            i += 1

    def _wheel(self, pos):
        # From Adafruit
        # Input a value 0 to 255 to get a color value.
        # The colours are a transition r - g - b - back to r.
        if pos < 0 or pos > 255:
            r = g = b = 0
        elif pos < 85:
            r = int(pos * 3)
            g = int(255 - pos * 3)
            b = 0
        elif pos < 170:
            pos -= 85
            r = int(255 - pos * 3)
            g = 0
            b = int(pos * 3)
        else:
            pos -= 170
            r = 0
            g = int(pos * 3)
            b = int(255 - pos * 3)
        return (r, g, b)

if __name__ == "__main__":
    myMenu = recipe.Menu()

    myled = LED(myMenu)
    # print(myled.non_cabinet_locations)
    
    # print(myled.spirit_color_dict)

    # print(myled.get_color_by_spirit("galliano"))

    # should be orange
    print(myled.get_color_name_from_rgb((255, 69, 0)))


    # myled.illuminate_location("L2", verbose=True, flash=True)
    # myled.illuminate_location(None)

    # Test: B22, fridge, K4, A2
    # myled.illuminate_spirit(["galliano", "prosecco", "rosso_amaro", "genepy"], verbose=True)
