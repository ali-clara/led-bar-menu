# The imports
from flask import Flask, render_template, redirect, url_for
from flask_classful import FlaskView, method, route, request
from titlecase import titlecase
import os
import threading
import time
import signal
import sys
import logging
import yaml

# try:
#     from led import LED
# except ImportError:
#     from services.led import LED

try: # run from this script
    from led import LED
    import recipe_parsing_helpers as recipe
    from randomizer import Randomizer as rands
    import parameter_helpers as params
except ImportError: # run from the main script
    from services import recipe_parsing_helpers as recipe
    from services.randomizer import Randomizer as rands
    from services import parameter_helpers as params
    from services.led import LED

# Define our directory path (where the 'services' directory lives, and where we do most of our useful work)
dir_path = os.path.join(os.path.dirname( __file__ ), os.pardir)

# Set up a logger for this module
logger = logging.getLogger(__name__)
# Set the lowest-severity log message the logger will handle (debug = lowest, critical = highest)
logger.setLevel(logging.DEBUG)
# Create a handler that saves logs to the log folder named as the current date
fh = logging.FileHandler(os.path.join(dir_path, "log", f"{time.strftime('%Y-%m-%d', time.localtime())}.log"))
fh.setLevel(logging.DEBUG)
logger.addHandler(fh)
# Create a formatter to specify our log format
formatter = logging.Formatter("%(levelname)s: %(asctime)s - %(name)s:  %(message)s", datefmt="%H:%M:%S")
fh.setFormatter(formatter)


logger.info("Starting Flask app")
params.add_or_update_param("menu_update_pending", True)

# app = Flask(__name__, template_folder=dir_path+"/templates")

class TestView(FlaskView):

    def __init__(self) -> None:

        # Initialize the other classes
        self.main_menu = recipe.Menu()
        super().__init__()
        self.lights = LED(self.main_menu)

        # Initialize a few class variables
        # Due to HTML wizardry and ghosts, class vars can be fucky if you try to use them in between website pages. For vars
        # that need more breadth, use params.yml
        # TODO: think about refactoring this whole script to not be a class.
        self.lit_up_ingredients = set([""])
        self.random_ten = []
        self.input_tags = []
        self.threads = []
       
        # Set up graceful shutdown by catching the keyboard interrupt signal
        def sigint_handler(signal, frame):
            self._shutdown()
            sys.exit(0)
        signal.signal(signal.SIGINT, sigint_handler)

        # Do a quick update before getting started
        self._quick_update()
    
    # This will trigger nicely if the script ends on its own, and poorly if hit with a keyboard interrupt. Think about that
    # def __del__(self):
    #     self._shutdown()
    
    def _shutdown(self):
        logger.info("Bye bye")
        self.lights.shutdown()
    
    def _quick_update(self):
        """Checks if we need to update the menu dictionary, and updates if so. Always disables lights flashing.
        """
        params.add_or_update_param("flashing", False)
        params.add_or_update_param("animation", False)

        need_menu_update = params.get_param("menu_update_pending")
        if need_menu_update:
            self.main_menu.update()
            self.lights.update()

        params.add_or_update_param("menu_update_pending", False)
    
    def _full_update(self):
        """Doesn't check if we need an update first, just does it anyway. Still disables lights flashing."""
        params.add_or_update_param("flashing", False)
        params.add_or_update_param("animation", False)
        self.main_menu.update()
        self.lights.update()
        params.add_or_update_param("menu_update_pending", False)
    
    def index(self):
        """The main page. Redirects to the menu
        This lives at http://localhost:5000/ or http://10.0.0.120:5000
        """
        return redirect(url_for('TestView:menu'), code=301)

    def not_found(self):
        return render_template("error404.html")

    @method("POST")
    @method("GET")
    def menu(self):
        """http://localhost:5000/menu"""

        # self._full_update()
        self._quick_update()

        # Initialize HTML args
        result_text = None

        collection_names, collection_notes = self._get_collection_info()

        # If we've gotten a change of state on the server (in this case, due to user entry),
        #   take a look at it.
        if request.method == "POST":
            # Clear the LEDS, if they're on
            self.lights.all_off()
            self.lit_up_ingredients.clear()
            lit_up_ingredients = []

            # When "post" is triggered, take a look at what happened in the HTML form. The value "request.form" is
            # a dictionary with key-value pairs "element-name" "element-entry". We use "element-name" to determine which
            # button was selected, and "element-entry" to determine the input info
            element_name = list(request.form.keys())[0]
            form_entry = request.form.get(element_name)

            # Lighting up cocktail or tag
            if element_name == "cocktail_input":
                logger.debug("Cocktail input")
                # Fuzzy string checking!
                is_recipe, recipe_match, recipe_score = recipe.check_match(form_entry, self.main_menu.get_recipe_names(), match_threshold=0.705)
                logger.debug(f"Recipe match results: {is_recipe}, {recipe_match}, {recipe_score}")
                is_ingredient, ingredient_match, ingredient_score = recipe.check_match(form_entry, self.main_menu.get_inventory(), match_threshold=0.75)
                logger.debug(f"Ingredient match results: {is_ingredient}, {ingredient_match}, {ingredient_score}")
                is_tag, tag_match, tag_score = recipe.check_match(form_entry, self.main_menu.get_used_tag_names(), match_threshold=0.75)
                logger.debug(f"Tag match results: {is_tag}, {tag_match}, {tag_score}")

                if is_recipe and recipe_score > ingredient_score and recipe_score > tag_score:
                    # Once we know the name of the cocktail, we can grab its ingredients
                    return redirect(url_for('TestView:resippy', arg=recipe_match), code=308)

                elif is_tag and tag_score > ingredient_score:
                    children = self.main_menu.expand_tag(tag_match)
                    [lit_up_ingredients.append(child) for child in children]
                    logger.info(f"Lighting up tag: {tag_match}")
                    self.lights.illuminate_spirits_by_group([lit_up_ingredients])

                elif is_ingredient:
                    logger.info(f"lighting up single ingredient: {ingredient_match}")
                    self.lights.illuminate_spirit([ingredient_match])

            # Sorting the menu by spirit
            elif element_name == "sort_input":
                logger.debug("Menu search & sort")
                is_ingredient, ingredient_match, ingredient_score = recipe.check_match(form_entry, self.main_menu.get_inventory(), match_threshold=0.75)
                logger.debug(f"Ingredient match results: {is_ingredient}, {ingredient_match}, {ingredient_score}")
                is_tag, tag_match, tag_score = recipe.check_match(form_entry, self.main_menu.get_used_tag_names(), match_threshold=0.75)
                logger.debug(f"Tag match results: {is_tag}, {tag_match}, {tag_score}")

                if is_tag and is_ingredient:
                    if tag_score > ingredient_score:
                        return redirect(url_for('TestView:collection', arg=tag_match))
                    else:
                        return redirect(url_for('TestView:collection', arg=recipe.format_as_recipe(ingredient_match)))
                
                elif is_tag:
                    return redirect(url_for('TestView:collection', arg=tag_match))

                elif is_ingredient:
                    return redirect(url_for('TestView:collection', arg=recipe.format_as_recipe(ingredient_match)))
                
            # Lighting up individual bottle
            elif element_name == "bottle_input":
                logger.debug("Bottle input")
                is_ingredient, ingredient_match, ingredient_score = recipe.check_match(form_entry, self.main_menu.get_inventory(), match_threshold=0.72)
                logger.debug(f"Ingredient match results: {is_ingredient}, {ingredient_match}, {ingredient_score}")
                if is_ingredient:
                    self.lights.illuminate_spirit(ingredient_match)
                    selected_loc = self.main_menu.get_coord_from_spirit(ingredient_match)
                    if selected_loc in self.main_menu.cabinet_locations:
                        result_text = f"Lighting up {recipe.format_as_recipe(ingredient_match)} in location {selected_loc}"
                    else:
                        result_text = f"Not lighting up {recipe.format_as_recipe(ingredient_match)} because it goes in the {recipe.format_as_recipe(selected_loc)}"

        return render_template('main_menu.html', 
                               options=self.main_menu.get_recipe_names(), 
                               ingredients=self.main_menu.inventory_user_facing, 
                               collections=collection_names,
                               notes=collection_notes,
                               baseSpirits=self.main_menu.base_spirit_cocktails,
                               baseSpiritCocktails = self.main_menu.base_spirit_cocktails.values(),
                               allIngredients=self.main_menu.get_used_ingredients_expanded(user_facing=True),
                               resultText=result_text,
                               )        

    @method("GET")
    @method("POST")
    def resippy(self, arg:str):
        """http://localhost:5000/recipe/arg"""

        # Reset some vars
        self.lights.all_off()
        self.lit_up_ingredients.clear()
        lit_up_ingredients = []
        # self._full_update()
        self._quick_update()

        # Grab the recipe
        # Unzip the mega list we created in get_ingredients()
        amounts, units, chosen_ingredients = map(list, zip(*self.main_menu.get_ingredients(arg)))
        logger.info(f"Recipe: {arg} \nIngredients: {chosen_ingredients}") 

        # Part 1 - the LEDS. Expand any children and call the LED class
        for ingredient in chosen_ingredients:
            # If it's a tag, expand it, check aliases for any children, and pass all that to LEDs
            # I'm being cavalier with what I chuck to the led class because it will only light up things it has a location for
            tag_name = recipe.format_as_recipe(ingredient)
            if tag_name in self.main_menu.get_used_tag_names():
                logger.info(f"Tag found: {tag_name}")
                children = self.main_menu.expand_tag(tag_name)
                full_tag = set(children)
                for child in children:
                    aliases = self.main_menu.expand_alias(child)
                    [full_tag.add(alias) for alias in aliases]
                logger.info(f"Tag fully expanded: {full_tag}")
                lit_up_ingredients.append(full_tag)
            # Otherwise it's not a tag, so just get any aliases and pass them to the LEDs
            else:
                aliases = self.main_menu.expand_alias(ingredient)
                # for alias in aliases:
                #     self.lit_up_ingredients.add(alias)
                lit_up_ingredients.append(aliases)

        colors = self.lights.illuminate_spirits_by_group(lit_up_ingredients, flash=False)
        print(colors)

        # Part 2 - the website. For each ingredient
        rendered_ingredients = []
        for ing in chosen_ingredients:
            # Check stock and format the ingredients
            if not self.main_menu.is_in_stock(ing):
                ingredient_display = recipe.format_as_recipe(ing) + " -- out of stock"
            else:
                ingredient_display = recipe.format_as_recipe(ing)
            rendered_ingredients.append(ingredient_display)

        notes = self.main_menu.menu_dict[arg]["notes"]
        
        # Then render the html page
        return render_template('recipe.html', header=recipe.format_as_recipe(arg), cocktail=arg, ingredients=rendered_ingredients, units=units, amounts=amounts, notes=notes, colors=colors)

    @method("POST")
    @method("GET")
    def collection(self, arg:str):
        """http://localhost:5000/collection/arg"""
        # Do some string processing to match our collection title formatting -
        #   replace any underscores or hyphens with spaces, and make it title case
        # self._full_update()
        self._quick_update()
        logger.info(f"Loading collection {arg}")
        
        if "-" in arg:
            title = titlecase(arg.replace("-", " "))
        else:
            title = recipe.format_as_recipe(arg)

        # If we've gotten a valid collection name, then load the available cocktails as dropdowns
        if title in self.main_menu.get_collection_names():
            logger.debug(f"{arg} found in collection names")
            collections_dict = self.main_menu.sort_by_collections()
            cocktails_in_collection = collections_dict[title]
            ingredients_list = []
            notes_list = []
            for cocktail in cocktails_in_collection:
                amounts, units, ingredients = map(list, zip(*self.main_menu.get_ingredients(cocktail))) 
                ingredients_list.append(ingredients)
                notes_list.append(self.main_menu.menu_dict[cocktail]["notes"])
            

            return render_template('collection.html', header=title+" Collection",
                               cocktails=cocktails_in_collection,
                               ingredients=ingredients_list,
                               didYouMean=None,
                               notes=notes_list)
        
        # Otherwise if we've gotten an ingredient or a tag, load all drinks featuring that ingredient
        elif title in self.main_menu.get_used_ingredients_expanded(user_facing=True) or title in self.main_menu.get_all_tag_names():
            logger.debug(f"{arg} found in ingredients/tags")
            cocktail_list, parent_tag = self.main_menu.get_cocktails_by_spirit(title)
            ingredients_list = []
            for cocktail in cocktail_list:
                ings = list(self.main_menu.menu_dict[cocktail]["ingredients"].keys())
                ingredients_list.append([recipe.format_as_recipe(ing) for ing in ings])
            
            return render_template('collection.html', header=title+" Drinks",
                                   cocktails=cocktail_list,
                                   ingredients=ingredients_list,
                                #    parentTag=parent_tag,
                                   didYouMean=parent_tag,
                                   spiritName=title,
                               )
        
        else:
            logger.debug(f"{arg} not found")
            return redirect(url_for('TestView:menu'))


    def _get_collection_info(self):

        # self._full_update()
        self._quick_update()

        # Load the descriptions
        file = os.path.join(dir_path, "config", "collections_descriptions.yml")
        try:
            with open(file) as stream:
                descriptions_dict = yaml.safe_load(stream)
        except TypeError as e:
            logger.error(f"Failed to read {file}: {e}")
        except FileNotFoundError as e:
            logger.error(f"No file: {e}")
        # Load the names
        collection_names = self.main_menu.get_collection_names()
        collection_names.sort()
        # Match the descriptions to the names
        collection_descriptions = []
        for name in collection_names:
            try:
                collection_descriptions.append(descriptions_dict[name])
            except KeyError as e:
                logger.error(f"Check your keys in collections_descriptions.yml, there's a mismatch with {e}")
                collection_descriptions.append("")
        
        return collection_names, collection_descriptions

    def collections_main_page(self):
        self._quick_update()
        # self._full_update()
        
        collection_names, collection_descriptions = self._get_collection_info()
        
        return render_template('collections_main.html', collections=collection_names, notes=collection_descriptions)

    @method("POST")
    @method("GET")
    def inventory(self):
        # self._full_update()
        self._quick_update()

        categories = self.main_menu.load_categories(user_facing=True)
        logger.debug(f"Loading categories: {categories}")
        # Not particularly interestd in citrus, so we can get rid of that
        if "Citrus" in categories:
            categories.pop("Citrus")

        return render_template('inventory.html', allIngredients=self.main_menu.inventory_user_facing, categories=categories)

    @method("POST")
    @method("GET")
    def random_cocktail_generator(self):
        self._quick_update()
        logger.info("Loading random cocktail generator")
        # self._full_update()
        random_recipe_options = rands.get_random_recipe_options()

        # What we want displayed on the website
        numrows = 2
        numcols = 5
        button_color = [None]*numrows*numcols

        if request.method == "POST":

            self.lights.all_off()
            # When "post" is triggered, take a look at what happened in the HTML form. The value "request.form" is
            # a dictionary with key-value pairs "element-name" "element-entry". We don't really care about the name,
            # but we can use it to grab the dict value
            element_name = list(request.form.keys())[0]
            # form_entry = request.form.get(element_name)

            # If we've hit one of the broader "Random X" buttons, we want to generate 10 random cocktails of that
            # formula. E.g Random Negroni, Random Last Word, Random Random
            if element_name in random_recipe_options or element_name == "Random Random":
                self.random_ten = []

                for row in range(numrows): # rows
                    self.random_ten.append([])
                    for _ in range(numcols): # columns
                        random_dict = rands.resolve_random_recipe(element_name)
                        ingredients = []
                        quantity = []

                        # Dane's monster string, currently getting killed by html
                        amounts = "\n".join("%s\n\t%s" % (
                            i, random_dict[i]['amount'] + ' ' + random_dict[i]['units']
                        ) for i in ingredients) + "\n\n"

                        for i in random_dict:
                            ingredient = recipe.format_as_recipe(i)
                            amount = random_dict[i]["amount"]
                            unit = random_dict[i]["units"]
                            if amount.lower() == "taste":
                                quantity.append("To taste (%s)" % unit)
                            else:
                                quantity.append(amount + " " + unit)
                            ingredients.append(ingredient)

                        self.random_ten[row].append([ingredients, quantity])
            # If we've selected one of the random recipes
            elif element_name.isnumeric():
                try:
                    index = int(element_name)
                    flattened_ten = []
                    for i in range(numrows):
                        [flattened_ten.append(rand) for rand in self.random_ten[i]]
                
                    ingredients, quantity = flattened_ten[index]
                except ValueError as e:
                    logger.error(f"Dane your random cocktail generator is misbehaving. Could not convert {element_name} to integer: {e}")
                except IndexError as e:
                    logger.error(f"Dane your random cocktail generator is misbehaving. Could not index cocktails: '{e}' not found in {self.random_ten}")
                else:
                    button_color[index] = "#657694"
                    for ing in ingredients:
                        self.lights.illuminate_spirit(ing)
            # If we've hit the "I'm feeling lucky" button
            elif element_name == "random existing":
                random_cocktail = rands.select_random_recipe(self.main_menu.sort_by_collections())
                return redirect(url_for('TestView:resippy', arg=random_cocktail))


        return render_template('randomizer.html', rand_options=random_recipe_options, cocktails=self.random_ten, 
                               rows=numrows, cols=numcols, button_color=button_color)

    def credits(self):
        return render_template('credits.html')

    @method("GET")
    @method("POST")
    def put_away_ingredient(self):
        self._quick_update()
        # self._full_update()

        # HTML args
        ingredient_selected = ""
        location_selected = ""

        if request.method == "POST":
            # Clear the LEDS, if they're on
            self.lights.all_off()
            self.lit_up_ingredients.clear()

            ingredient_input = request.form["ingredient_input"]

            # Check to see if the input matches an ingredient or tag in our database
            is_ingredient, ingredient_match, ingredient_score = recipe.check_match(ingredient_input, self.main_menu.get_inventory(), match_threshold=0.75)
            # print(is_ingredient, ingredient_match, ingredient_score)
            is_tag, tag_match, tag_score = recipe.check_match(ingredient_input, self.main_menu.get_used_tag_names(), match_threshold=0.75)
            # print(is_tag, tag_match, tag_score)

            if is_ingredient and ingredient_score > tag_score:
                # self.lit_up_ingredients.add(ingredient_match)
                # print("from put_away:")
                self.lights.illuminate_spirit(ingredient_match)

                # Update the website display
                ingredient_selected = recipe.format_as_recipe(ingredient_match)
                # location_selected = self.main_menu.spirit_dict[ingredient_match].title()
                location_selected = self.main_menu.get_coord_from_spirit(ingredient_match)

                # self.lights.illuminate_location(location_selected)

            # elif is_tag and tag_score > ingredient_score or tag_score == ingredient_score:
            #     if tag_score != 0:
            #         # If it's a tag, we need to get all the spirits it describes
            #         children = recipe.expand_tag(tag_match, self.tags_dict)
            #         # Turn on those LEDs
            #         [self.lit_up_ingredients.add(child) for child in children]
            #         self.lights.illuminate_spirit(self.lit_up_ingredients)
            #         # Get and format the cabinet locations of each child spirit
            #         locations = ""
            #         ingredients = ""
            #         print(self.location_dict)
            #         for child in children:
            #             print(child)
            #             try:
            #                 locations = locations + recipe.format_as_recipe(self.location_dict[recipe.format_as_recipe(child)]) + ", "
            #                 ingredients = ingredients + recipe.format_as_recipe(child) + ", "
            #             except KeyError as e:
            #                 print(f"Could not find {e} in the dictionary of cabinet locations.")

            #         # Update the website display
            #         location_selected = locations[0:-2] # Trim off the last two characters (comma and space)
            #         ingredient_selected = ingredients[0:-2]

        return render_template('put_away_ingredient.html', ingredients=self.main_menu.inventory,
                               ingredientSelected=ingredient_selected, locationSelected=location_selected)
      
 
    @method("GET")
    @method("POST")
    def test_dropdown(self):
        fruits = ["Apple", "Orange", "Grapes", "Berry", "Mango", "Banana"]
        return render_template("test_dropdown.html", testList=fruits)
    
    
    @method("GET")
    @method("POST")
    def test_datalist(self):
        fruits = ["Apple", "Orange", "Grapes", "Berry", "Mango", "Banana"]
        return render_template("test_datalist.html", testList=fruits)
    
    def preview_cabinet_loc(self, coordinate):
        # self._full_update()
        self._quick_update()
        if coordinate in self.main_menu.cabinet_locations:
            # Spin up a thread to flash the LEDs in that location
            params.add_or_update_param("flashing", True)
            t = threading.Thread(target=self.lights.illuminate_location, args=(coordinate, True, False))
            t.start()

            self.threads.append(t)
            # self.lights.illuminate_location(self.input_coord, flash=True)
            # result = f'Lighting up coordinate {coordinate}'

            # self.lights.illuminate_location(coordinate)

            if coordinate in self.main_menu.unused_locations or coordinate in self.main_menu.non_cabinet_locations:
                result = f'{coordinate} is valid and empty.'
            elif coordinate in self.main_menu.used_locations:
                occupying_spirit = self.main_menu.get_spirit_from_coord(coordinate)
                result = f'{coordinate} is currently occupied by {recipe.format_as_recipe(occupying_spirit)}'
        else:
            result = f'Warning - "{coordinate}" is not a cabinet coordinate. If that was intentional, carry on.'
        return result
    
    @method("GET")
    @method("POST")
    def modify_spirits(self):
        """Developer mode babey"""
        self._quick_update()
        # self._full_update()

        # Set some initial parameters. These get passed to the HTML as result strings for the user
        # (e.g "Successfully added Roku Gin at coordinate A7" or "Failed to remove St Germain")
        recipe_result = ""
        remove_result = ""
        add_result = ""
        move_result = ""
        input_spirit = ""
        input_coord = ""
        move_spirit = ""
        move_coord = ""
        input_tags = []

        if request.method == "POST":
            # Clear the LEDS, if they're on
            self.lights.all_off()
            # Cancel adding recipe
            if "btn_cancel_recipe" in request.form.keys():
                pass
            # Add recipe
            elif "btn_add_recipe" in request.form.keys():
                logger.debug("Add recipe")
                logger.debug(f"Input: {request.form.keys()}")
                # Pull out the name, collection, and notes directly with their keys.
                recipe_name = request.form["input_recipe_name"]
                recipe_collection = request.form["input_recipe_collection"]
                recipe_notes = request.form["input_recipe_notes"]
                # Since we can have an arbitrary number of ingredients, extracting them is slightly different.
                # The cocktail ingredients, amounts, and units - respectively - start after "input_recipe_notes"
                # To get them organized nicely, we start at the appropriate index and grab every third dictionary value.
                cocktail_makeup = list(request.form.values())[3:]
                ingredients = cocktail_makeup[0::3]
                amounts = cocktail_makeup[1::3]
                units = cocktail_makeup[2::3]
                # Update the external yaml file with our new info
                result, updated_name = self.main_menu.update_recipe_yaml(recipe_name, recipe_collection, recipe_notes,
                                          ingredients, amounts, units)
                if result:
                    recipe_result = f"Successfully added {updated_name}!"
                else:
                    recipe_result = f"Failed to add {updated_name}. Sure would be great if we had logs published to the website"
            # Cancel adding or previewing spirit
            elif "btn_cancel_spirit" in request.form.keys():
                logger.debug("Cancel spirit")
                input_spirit = ""
                input_coord = ""
                self.input_tags = []
            # Add or preview spirit
            elif "input_add_spirit" in request.form.keys():
                logger.debug("Add spirit")
                logger.debug(f"Input: {request.form.keys()}")
                # Get the values of the html input elements
                input_spirit = request.form["input_add_spirit"]
                input_coord = request.form["input_add_coord"].upper()
                # Tags come through as dictionary keys, for some goddamn reason. Tried to make it be any different and could not.
                # Find tags through the intersection of the dict keys with our list of tag names
                tags = set(request.form.keys()).intersection(self.main_menu.get_all_tag_names())
                if len(tags) >= 1:
                    self.input_tags = list(tags)
                # Preview mode
                if "btn_preview_spirit" in request.form.keys():
                    logger.debug("Preview spirit")
                    add_result = self.preview_cabinet_loc(input_coord)
                # Add mode
                elif "btn_add_spirit" in request.form.keys():
                    logger.debug("Confirm add spirit")
                    # Try to update the CSV and return the result.
                    result = self.main_menu.add_spirit(input_spirit, input_coord, self.input_tags)
                    if result:
                        add_result = f"Successfully added {input_spirit} to inventory"
                    else:
                        add_result = f"Failed to add {input_spirit}. Hmm."
                    # Update the html display
                    input_spirit = ""
                    input_coord = ""
                    self.input_tags = []
            # Move spirit
            elif "input_move_spirit" in request.form.keys():
                logger.debug("moving!")
                logger.debug(f"Input: {request.form.keys()}")
                # Get the values of the html input elements
                move_spirit = request.form["input_move_spirit"]
                move_coord = request.form["input_move_coord"].upper()
                if "btn_preview_spirit" in request.form.keys():
                    logger.debug("preview move")
                    # Light up and report the old location
                    # old_coord = self.main_menu.spirit_dict[recipe.format_as_inventory(move_spirit)]
                    old_coord = self.main_menu.get_coord_from_spirit(move_spirit)
                    move_result = f"{move_spirit} is currently at location {old_coord}. \n"
                    # Light up and report the new location, if it's valid
                    move_result += self.preview_cabinet_loc(move_coord)
                elif "btn_move_spirit" in request.form.keys():
                    logger.debug("move")
                    # Try to update the CSV and return the result.
                    result = self.main_menu.add_spirit(move_spirit, move_coord, tags=[])
                    if result:
                        move_result = f"Successfully moved {move_spirit} to {move_coord}."
                    else:
                        move_result = f"Failed to move {move_spirit}. Hmm."
                    # Update the html display
                    move_spirit = ""
                    move_coord = ""
            # Remove spirit
            elif "btn_remove_spirit" in request.form.keys():
                logger.debug("Remove spirit")
                spirit_to_remove = request.form["input_remove_spirit"]
                # Have a popup window here that asks if you're sure. While the window is up, have the 
                # spirit leds flash
                spirit_to_remove = recipe.format_as_inventory(spirit_to_remove)
                result = self.main_menu.remove_spirit(spirit_to_remove)
                if result:
                    remove_result = f"Successfully removed {spirit_to_remove} from inventory"
                else:
                    remove_result = f"Failed to remove {spirit_to_remove}. Does that spirit exist?"
            elif "input_add_tag" in request.form.keys():
                logger.debug("Add tag")
                logger.debug(f"Input: {request.form.keys()}")

                # Get the inputs
                input_tag = request.form["input_add_tag"]
                input_tag_category = request.form["input_meta_tag"]
                # Like above, spirits assigned via the dropdown come through as dictionary keys.
                # Find spirits through the intersection of the dict keys with our inventory list
                spirits_for_tag = set(request.form.keys()).intersection(self.main_menu.inventory_user_facing)
                
                parent_tags = set(request.form.keys()).intersection(self.main_menu.get_all_tag_names())

                logger.debug(f"Found parent tags {parent_tags} for child tag {input_tag}")
                
                self.main_menu.add_tag(input_tag, input_tag_category, spirits_for_tag, parent_tags)

        
        params.add_or_update_param("menu_update_pending", True)

        return render_template('modify_spirits.html', 
                               # These are constants
                               collections=self.main_menu.get_collection_names(),
                               spiritList=self.main_menu.inventory_user_facing,
                               tagList=self.main_menu.get_all_tag_names(),
                               tagsDictOrganized=self.main_menu.tags_dict_organized,
                               metaTagList=self.main_menu.get_meta_tags(),
                               tagAndSpiritList=[*self.main_menu.inventory_user_facing, *self.main_menu.get_all_tag_names()], 
                               # These change as a result of user input
                               inputSpirit=input_spirit, 
                               inputCoord=input_coord,
                               inputTags=self.input_tags,
                               moveSpiritDisplay=move_spirit,
                               moveCoordDisplay=move_coord,
                               recipeResultString=recipe_result, 
                               removeResultString=remove_result, 
                               addResultString=add_result,
                               moveResultString=move_result,
                               )
    
    @method("GET")
    def animation(self):
        params.add_or_update_param("animation", True)
        # t = threading.Thread(target=self.lights.animate_generalized, args=(self.lights.splash, 3),
        #                      kwargs={"cx": 5, "cy": 10})
        t = threading.Thread(target=self.lights.animate_generalized, args=(self.lights.screensaver, 5),
                             kwargs={"cx": 10, "cy": 10, "rball": 4})
        t.start()
        self.threads.append(t)

        return render_template("empty_template.html")


# TestView.register(app, route_base = '/')

if __name__ == "__main__":
#     TestView.register(app, route_base = '/')
#     app.register_error_handler(404, TestView.not_found)
#     app.run(host='0.0.0.0', port=5000, debug=True)

    test = TestView()

